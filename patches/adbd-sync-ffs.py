#!/usr/bin/env python3
"""Patch system/core/adb/daemon/usb.cpp to support synchronous FunctionFS (no AIO)
when sys.usb.ffs.aio_compat=1, avoiding Linux 3.18 MTK mu3d/f_fs AIO corruption and EOF.
"""
import sys

path = sys.argv[1]
src = open(path, "r", encoding="utf-8").read()

if "UsbFfsSyncConnection" in src:
    print("Already patched:", path)
    sys.exit(0)

# 1. Ensure <fcntl.h> and "adb.h" are included
inc_target = '#include <errno.h>\n'
inc_repl = '#include <errno.h>\n#include <fcntl.h>\n'
assert inc_target in src, "Missing <errno.h> include"
src = src.replace(inc_target, inc_repl, 1)

hdr_target = '#include "adb_utils.h"\n'
hdr_repl = '#include "adb.h"\n#include "adb_utils.h"\n'
assert hdr_target in src, 'Missing "adb_utils.h" include'
src = src.replace(hdr_target, hdr_repl, 1)

# 2. Insert UsbFfsSyncConnection right before usb_ffs_open_thread()
sync_class = r'''
struct UsbFfsSyncConnection : public BlockingConnection {
    UsbFfsSyncConnection(unique_fd control, unique_fd read, unique_fd write,
                         std::promise<void> destruction_notifier)
        : closed_(false),
          destruction_notifier_(std::move(destruction_notifier)),
          control_fd_(std::move(control)),
          read_fd_(std::move(read)),
          write_fd_(std::move(write)) {
        LOG(INFO) << "UsbFfsSyncConnection constructed (sync f_fs, no AIO)";
        monitor_event_fd_.reset(eventfd(0, EFD_CLOEXEC));
        if (monitor_event_fd_.get() == -1) {
            PLOG(FATAL) << "failed to create monitor eventfd";
        }
        dummy_fd_.reset(adb_open("/dev/null", O_RDWR | O_CLOEXEC));
        StartMonitor();
    }

    ~UsbFfsSyncConnection() override {
        LOG(INFO) << "UsbFfsSyncConnection being destroyed";
        Close();
        if (monitor_thread_.joinable()) {
            monitor_thread_.join();
        }
        control_fd_.reset();
        read_fd_.reset();
        write_fd_.reset();
        dummy_fd_.reset();
        monitor_event_fd_.reset();
        destruction_notifier_.set_value();
    }

    bool Read(apacket* packet) override final {
        if (!ReadExact(read_fd_.get(), &packet->msg, sizeof(packet->msg))) {
            return false;
        }
        if (packet->msg.data_length > MAX_PAYLOAD) {
            LOG(ERROR) << "UsbFfsSyncConnection: oversize payload " << packet->msg.data_length;
            return false;
        }
        if (packet->msg.data_length > 0) {
            packet->payload.resize(packet->msg.data_length);
            if (!ReadExact(read_fd_.get(), packet->payload.data(), packet->msg.data_length)) {
                return false;
            }
        }
        return true;
    }

    bool Write(apacket* packet) override final {
        if (!WriteExact(write_fd_.get(), &packet->msg, sizeof(packet->msg))) {
            return false;
        }
        if (!packet->payload.empty()) {
            if (!WriteExact(write_fd_.get(), packet->payload.data(), packet->payload.size())) {
                return false;
            }
        }
        return true;
    }

    bool DoTlsHandshake(RSA*, std::string*) override final {
        LOG(FATAL) << "TLS not supported on UsbFfsSyncConnection";
        return false;
    }

    void Close() override final {
        if (closed_.exchange(true)) {
            return;
        }
        uint64_t notify = 1;
        if (monitor_event_fd_.get() >= 0) {
            TEMP_FAILURE_RETRY(adb_write(monitor_event_fd_.get(), &notify, sizeof(notify)));
        }
        if (read_fd_.get() >= 0) {
            ioctl(read_fd_.get(), FUNCTIONFS_CLEAR_HALT);
        }
        if (write_fd_.get() >= 0) {
            ioctl(write_fd_.get(), FUNCTIONFS_CLEAR_HALT);
        }
        if (dummy_fd_.get() >= 0) {
            if (read_fd_.get() >= 0) {
                TEMP_FAILURE_RETRY(dup2(dummy_fd_.get(), read_fd_.get()));
            }
            if (write_fd_.get() >= 0) {
                TEMP_FAILURE_RETRY(dup2(dummy_fd_.get(), write_fd_.get()));
            }
        }
    }

    void Reset() override final { Close(); }

  private:
    static constexpr size_t kSyncBulkSize = 16384;

    bool ReadExact(int fd, void* data, size_t len) {
        char* buf = static_cast<char*>(data);
        while (len > 0) {
            if (closed_.load()) {
                return false;
            }
            size_t chunk = std::min(kSyncBulkSize, len);
            ssize_t n = TEMP_FAILURE_RETRY(adb_read(fd, buf, chunk));
            if (n < 0) {
                PLOG(INFO) << "UsbFfsSyncConnection: read error";
                return false;
            }
            if (n == 0) {
                if (closed_.load()) {
                    return false;
                }
                // Ignore USB Zero-Length Packets (ZLP)
                continue;
            }
            buf += n;
            len -= static_cast<size_t>(n);
        }
        return true;
    }

    bool WriteExact(int fd, const void* data, size_t len) {
        const char* buf = static_cast<const char*>(data);
        while (len > 0) {
            if (closed_.load()) {
                return false;
            }
            size_t chunk = std::min(kSyncBulkSize, len);
            ssize_t n = TEMP_FAILURE_RETRY(adb_write(fd, buf, chunk));
            if (n <= 0) {
                PLOG(INFO) << "UsbFfsSyncConnection: write error";
                return false;
            }
            buf += n;
            len -= static_cast<size_t>(n);
        }
        return true;
    }

    void StartMonitor() {
        monitor_thread_ = std::thread([this]() {
            adb_thread_setname("UsbFfsSync-mon");
            bool bound = false;
            bool running = true;
            while (running && !closed_.load()) {
                adb_pollfd pfd[2] = {
                    { .fd = control_fd_.get(), .events = POLLIN, .revents = 0 },
                    { .fd = monitor_event_fd_.get(), .events = POLLIN, .revents = 0 },
                };
                int timeout_ms = bound ? -1 : 5000;
                int rc = TEMP_FAILURE_RETRY(adb_poll(pfd, 2, timeout_ms));
                if (rc <= 0 || pfd[1].revents) {
                    break;
                }
                struct usb_functionfs_event event;
                rc = TEMP_FAILURE_RETRY(adb_read(control_fd_.get(), &event, sizeof(event)));
                if (rc != sizeof(event)) {
                    break;
                }
                switch (event.type) {
                    case FUNCTIONFS_BIND:
                        bound = true;
                        break;
                    case FUNCTIONFS_ENABLE:
                        break;
                    case FUNCTIONFS_DISABLE:
                    case FUNCTIONFS_UNBIND:
                        running = false;
                        break;
                    case FUNCTIONFS_SETUP:
                        if ((event.u.setup.bRequestType & USB_DIR_IN)) {
                            ssize_t wr = adb_write(control_fd_.get(), "", 0);
                            (void)wr;
                        } else {
                            std::string buf(event.u.setup.wLength + 1, '\0');
                            ssize_t rd = adb_read(control_fd_.get(), buf.data(), buf.size());
                            (void)rd;
                        }
                        break;
                    default:
                        break;
                }
            }
            Close();
        });
    }

    std::atomic<bool> closed_;
    std::promise<void> destruction_notifier_;
    unique_fd control_fd_;
    unique_fd read_fd_;
    unique_fd write_fd_;
    unique_fd dummy_fd_;
    unique_fd monitor_event_fd_;
    std::thread monitor_thread_;
};

'''

open_target = 'static void usb_ffs_open_thread() {\n'
assert open_target in src, "Missing usb_ffs_open_thread"
src = src.replace(open_target, sync_class + open_target, 1)

# 3. Switch usb_ffs_open_thread to UsbFfsSyncConnection when sys.usb.ffs.aio_compat=1
conn_target = '''        transport->SetConnection(std::make_unique<UsbFfsConnection>(
                std::move(control), std::move(bulk_out), std::move(bulk_in),
                std::move(destruction_notifier)));'''

conn_repl = '''        if (android::base::GetBoolProperty("sys.usb.ffs.aio_compat", false)) {
            transport->SetConnection(std::make_unique<BlockingConnectionAdapter>(
                    std::make_unique<UsbFfsSyncConnection>(
                            std::move(control), std::move(bulk_out), std::move(bulk_in),
                            std::move(destruction_notifier))));
        } else {
            transport->SetConnection(std::make_unique<UsbFfsConnection>(
                    std::move(control), std::move(bulk_out), std::move(bulk_in),
                    std::move(destruction_notifier)));
        }'''

assert conn_target in src, "Missing SetConnection block"
src = src.replace(conn_target, conn_repl, 1)

open(path, "w", encoding="utf-8").write(src)
print("Successfully patched", path)
