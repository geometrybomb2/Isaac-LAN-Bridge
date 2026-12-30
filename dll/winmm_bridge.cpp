#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <winsock2.h>
#include <ws2tcpip.h>
#include <mstcpip.h>
#include <windows.h>
#include <mmsystem.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <vector>

#ifndef SIO_KEEPALIVE_VALS
#define SIO_KEEPALIVE_VALS _WSAIOW(IOC_VENDOR, 4)
#endif
struct BridgeTcpKeepAlive {
    u_long onoff;
    u_long keepalivetime;
    u_long keepaliveinterval;
};

// ============================================================================
// System32 winmm.dll lazy forwarding (loader-lock safe)
// ============================================================================
static INIT_ONCE g_winmmOnce = INIT_ONCE_STATIC_INIT;
static INIT_ONCE g_bridgeOnce = INIT_ONCE_STATIC_INIT;
static HMODULE g_realWinmm = nullptr;

static BOOL CALLBACK LoadRealWinmm(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t sysPath[MAX_PATH];
    UINT n = GetSystemDirectoryW(sysPath, MAX_PATH);
    if (n == 0 || n >= MAX_PATH - 16) return FALSE;
    wcscpy_s(sysPath + n, MAX_PATH - n, L"\\winmm.dll");
    g_realWinmm = LoadLibraryExW(sysPath, nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    return g_realWinmm != nullptr;
}

template <typename Fn>
static Fn RealWinmm(const char* name) {
    if (!InitOnceExecuteOnce(&g_winmmOnce, LoadRealWinmm, nullptr, nullptr)) {
        return nullptr;
    }
    return reinterpret_cast<Fn>(GetProcAddress(g_realWinmm, name));
}

static void EnsureBridgeInitialized();

// ============================================================================
// Exact 32-bit EOS P2P C API types (pack 8, __stdcall)
// ============================================================================
#pragma pack(push, 8)

typedef int32_t EOS_Bool;
typedef int32_t EOS_EResult;
typedef uint64_t EOS_NotificationId;
typedef void* EOS_HPlatform;
typedef void* EOS_HP2P;
typedef void* EOS_ProductUserId;

enum : EOS_EResult {
    EOS_Success = 0,
    EOS_NotFound = 18,
    EOS_InvalidParameters = 2,
};

struct EOS_P2P_SocketId {
    int32_t ApiVersion;
    char SocketName[33];
};

struct EOS_P2P_SendPacketOptions {
    int32_t ApiVersion;
    EOS_ProductUserId LocalUserId;
    EOS_ProductUserId RemoteUserId;
    const EOS_P2P_SocketId* SocketId;
    uint8_t Channel;
    uint32_t DataLengthBytes;
    const void* Data;
    EOS_Bool bAllowDelayedDelivery;
    int32_t Reliability;
    EOS_Bool bDisableAutoAcceptConnection;
};

struct EOS_P2P_GetNextReceivedPacketSizeOptions {
    int32_t ApiVersion;
    EOS_ProductUserId LocalUserId;
    const uint8_t* RequestedChannel;
};

struct EOS_P2P_ReceivePacketOptions {
    int32_t ApiVersion;
    EOS_ProductUserId LocalUserId;
    uint32_t MaxDataSizeBytes;
    const uint8_t* RequestedChannel;
};

struct EOS_P2P_AcceptConnectionOptions {
    int32_t ApiVersion;
    EOS_ProductUserId LocalUserId;
    EOS_ProductUserId RemoteUserId;
    const EOS_P2P_SocketId* SocketId;
};

struct EOS_P2P_AddNotifyPeerConnectionRequestOptions {
    int32_t ApiVersion;
    EOS_ProductUserId LocalUserId;
    const EOS_P2P_SocketId* SocketId;
};

struct EOS_P2P_OnIncomingConnectionRequestInfo {
    void* ClientData;
    EOS_ProductUserId LocalUserId;
    EOS_ProductUserId RemoteUserId;
    const EOS_P2P_SocketId* SocketId;
};

#pragma pack(pop)

typedef void (__stdcall *EOS_P2P_OnIncomingConnectionRequestCallback)(
    const EOS_P2P_OnIncomingConnectionRequestInfo* Data);

typedef EOS_EResult (__stdcall *Fn_EOS_P2P_SendPacket)(EOS_HP2P, const EOS_P2P_SendPacketOptions*);
typedef EOS_EResult (__stdcall *Fn_EOS_P2P_GetNextReceivedPacketSize)(EOS_HP2P, const EOS_P2P_GetNextReceivedPacketSizeOptions*, uint32_t*);
typedef EOS_EResult (__stdcall *Fn_EOS_P2P_ReceivePacket)(EOS_HP2P, const EOS_P2P_ReceivePacketOptions*, EOS_ProductUserId*, EOS_P2P_SocketId*, uint8_t*, void*, uint32_t*);
typedef EOS_EResult (__stdcall *Fn_EOS_P2P_AcceptConnection)(EOS_HP2P, const EOS_P2P_AcceptConnectionOptions*);
typedef EOS_NotificationId (__stdcall *Fn_EOS_P2P_AddNotifyPeerConnectionRequest)(EOS_HP2P, const EOS_P2P_AddNotifyPeerConnectionRequestOptions*, void*, EOS_P2P_OnIncomingConnectionRequestCallback);
typedef void (__stdcall *Fn_EOS_P2P_RemoveNotifyPeerConnectionRequest)(EOS_HP2P, EOS_NotificationId);
typedef void (__stdcall *Fn_EOS_Platform_Tick)(EOS_HPlatform);
typedef EOS_EResult (__stdcall *Fn_EOS_ProductUserId_ToString)(EOS_ProductUserId, char*, int32_t*);
typedef EOS_ProductUserId (__stdcall *Fn_EOS_ProductUserId_FromString)(const char*);

// ============================================================================
// Wire Protocol (pack 1) — single TCP port, works with Porthole & Wi-Fi LAN
// ============================================================================
#pragma pack(push, 1)
struct WireHeader {
    uint32_t magic;       // 0x49534C4E ("ISLN")
    uint8_t  type;        // 1=HELLO, 2=DATA, 3=PING, 4=PONG, 5=PEER_LEFT
    uint8_t  channel;
    uint16_t payloadLen;
    char     senderPuid[33];
    char     targetPuid[33];
    char     socketName[33];
};
#pragma pack(pop)

static constexpr uint32_t WIRE_MAGIC = 0x49534C4E;
static constexpr uint8_t  MSG_HELLO     = 1;
static constexpr uint8_t  MSG_DATA      = 2;
static constexpr uint8_t  MSG_PING      = 3;
static constexpr uint8_t  MSG_PONG      = 4;
static constexpr uint8_t  MSG_PEER_LEFT = 5;
static constexpr uint16_t MAX_PAYLOAD   = 65000;

// ============================================================================
// Bridge Config & Logging
// ============================================================================
struct BridgeConfig {
    bool enabled = false;
    bool isHost = false;
    uint16_t port = 27055;
    std::string hostAddress = "auto";
    bool fallbackToEOS = true;
    bool debugLog = true;
};

static BridgeConfig g_cfg;
static std::wstring g_logPath;
static std::mutex g_logMutex;

static void BridgeLog(const char* fmt, ...) {
    if (!g_cfg.debugLog || g_logPath.empty()) return;
    char buf[1024];
    va_list args;
    va_start(args, fmt);
    vsnprintf(buf, sizeof(buf), fmt, args);
    va_end(args);

    SYSTEMTIME st;
    GetLocalTime(&st);
    std::lock_guard<std::mutex> lock(g_logMutex);
    FILE* f = _wfopen(g_logPath.c_str(), L"a");
    if (!f) return;
    fprintf(f, "[%02d:%02d:%02d.%03d] %s\n", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds, buf);
    fclose(f);
}

static std::string NarrowFromWide(const std::wstring& ws) {
    if (ws.empty()) return {};
    int sz = WideCharToMultiByte(CP_UTF8, 0, ws.c_str(), (int)ws.size(), nullptr, 0, nullptr, nullptr);
    std::string s(sz, '\0');
    WideCharToMultiByte(CP_UTF8, 0, ws.c_str(), (int)ws.size(), s.data(), sz, nullptr, nullptr);
    return s;
}

static void LoadConfig(const std::wstring& exeDir) {
    std::wstring iniPath = exeDir + L"\\isaac_lan_bridge.ini";
    g_logPath = exeDir + L"\\isaac_lan_bridge.log";

    g_cfg.enabled = GetPrivateProfileIntW(L"Bridge", L"Enabled", 0, iniPath.c_str()) != 0;
    g_cfg.fallbackToEOS = GetPrivateProfileIntW(L"Bridge", L"FallbackToEOS", 1, iniPath.c_str()) != 0;
    g_cfg.debugLog = GetPrivateProfileIntW(L"Bridge", L"DebugLog", 1, iniPath.c_str()) != 0;
    int portVal = GetPrivateProfileIntW(L"Bridge", L"Port", 27055, iniPath.c_str());
    if (portVal < 1 || portVal > 65534) portVal = 27055;
    g_cfg.port = static_cast<uint16_t>(portVal);

    wchar_t roleBuf[64]{};
    GetPrivateProfileStringW(L"Bridge", L"Role", L"client", roleBuf, 64, iniPath.c_str());
    g_cfg.isHost = (_wcsicmp(roleBuf, L"host") == 0);

    wchar_t addrBuf[256]{};
    GetPrivateProfileStringW(L"Bridge", L"HostAddress", L"auto", addrBuf, 256, iniPath.c_str());
    g_cfg.hostAddress = NarrowFromWide(addrBuf);
    if (g_cfg.hostAddress.empty()) g_cfg.hostAddress = "auto";

    // Rotate log file if > 2 MB so it never grows unbounded across sessions
    if (g_cfg.debugLog && !g_logPath.empty()) {
        WIN32_FILE_ATTRIBUTE_DATA fad{};
        if (GetFileAttributesExW(g_logPath.c_str(), GetFileExInfoStandard, &fad)) {
            ULONGLONG sz = (static_cast<ULONGLONG>(fad.nFileSizeHigh) << 32) | fad.nFileSizeLow;
            if (sz > 2ULL * 1024ULL * 1024ULL) {
                std::wstring oldPath = g_logPath + L".old";
                MoveFileExW(g_logPath.c_str(), oldPath.c_str(), MOVEFILE_REPLACE_EXISTING);
            }
        }
    }
}

// ============================================================================
// Bridge Runtime State
// ============================================================================
static Fn_EOS_P2P_SendPacket                        g_realSendPacket = nullptr;
static Fn_EOS_P2P_GetNextReceivedPacketSize         g_realGetNextSize = nullptr;
static Fn_EOS_P2P_ReceivePacket                     g_realReceivePacket = nullptr;
static Fn_EOS_P2P_AcceptConnection                  g_realAcceptConn = nullptr;
static Fn_EOS_P2P_AddNotifyPeerConnectionRequest    g_realAddNotifyConn = nullptr;
static Fn_EOS_P2P_RemoveNotifyPeerConnectionRequest g_realRemoveNotifyConn = nullptr;
static Fn_EOS_Platform_Tick                         g_realPlatformTick = nullptr;
static Fn_EOS_ProductUserId_ToString                g_puidToString = nullptr;
static Fn_EOS_ProductUserId_FromString              g_puidFromString = nullptr;

static std::atomic<bool> g_running{false};
static std::atomic<bool> g_wsaReady{false};
static std::atomic<uint64_t> g_txLan{0}, g_txEos{0}, g_rxLan{0}, g_rxEos{0};

struct LinkMetrics {
    double rttSumMs = 0.0;
    double rttMaxMs = 0.0;
    double jitterSumMs = 0.0;
    double lastRttMs = -1.0;
    uint64_t samples = 0;
};
static std::mutex g_metricsMutex;
static LinkMetrics g_linkMetrics;
static LARGE_INTEGER g_qpcFreq{};

static void ResetLinkMetrics() {
    std::lock_guard<std::mutex> lock(g_metricsMutex);
    g_linkMetrics = LinkMetrics{};
}

static void LogAndMaybeResetLinkQuality(bool reset) {
    LinkMetrics snap{};
    {
        std::lock_guard<std::mutex> lock(g_metricsMutex);
        snap = g_linkMetrics;
        if (reset) g_linkMetrics = LinkMetrics{};
    }
    if (snap.samples == 0) return;
    double avg = snap.rttSumMs / static_cast<double>(snap.samples);
    double jit = snap.samples > 1 ? (snap.jitterSumMs / static_cast<double>(snap.samples - 1)) : 0.0;
    BridgeLog(
        "LinkQuality: rtt_avg=%.1fms rtt_max=%.1fms jitter=%.1fms samples=%llu tx_lan=%llu rx_lan=%llu tx_eos=%llu rx_eos=%llu",
        avg, snap.rttMaxMs, jit,
        (unsigned long long)snap.samples,
        (unsigned long long)g_txLan.load(),
        (unsigned long long)g_rxLan.load(),
        (unsigned long long)g_txEos.load(),
        (unsigned long long)g_rxEos.load()
    );
}

static void RecordRttSample(double rttMs) {
    if (rttMs < 0.0 || rttMs > 10000.0) return;
    bool shouldLog = false;
    {
        std::lock_guard<std::mutex> lock(g_metricsMutex);
        if (g_linkMetrics.lastRttMs >= 0.0) {
            g_linkMetrics.jitterSumMs += std::fabs(rttMs - g_linkMetrics.lastRttMs);
        }
        g_linkMetrics.lastRttMs = rttMs;
        g_linkMetrics.rttSumMs += rttMs;
        if (rttMs > g_linkMetrics.rttMaxMs) g_linkMetrics.rttMaxMs = rttMs;
        g_linkMetrics.samples++;
        if (g_linkMetrics.samples % 12 == 0) shouldLog = true;
    }
    if (shouldLog) {
        LogAndMaybeResetLinkQuality(false);
    }
}

static std::mutex g_puidMutex;
static std::string g_localPuid;
static EOS_ProductUserId g_localPuidHandle = nullptr;

struct IncomingPacket {
    std::string senderPuid;
    std::string socketName;
    uint8_t channel;
    std::vector<uint8_t> data;
};

struct PendingNotify {
    std::string remotePuid;
    std::string socketName;
};

struct ConnNotifyEntry {
    EOS_NotificationId id;
    EOS_ProductUserId localUserId;
    EOS_P2P_SocketId socketId;
    bool hasSocketFilter;
    void* clientData;
    EOS_P2P_OnIncomingConnectionRequestCallback callback;
};

static std::mutex g_rxMutex;
static std::deque<IncomingPacket> g_rxQueue;

static std::mutex g_notifyMutex;
static std::vector<ConnNotifyEntry> g_connNotifiers;
static std::deque<PendingNotify> g_pendingNotifies;
static std::set<std::string> g_notifiedPeers;

static std::mutex g_peerMutex;
static std::set<std::string> g_lanPeers;        // PUIDs reachable via LAN bridge
static std::map<std::string, SOCKET> g_hostPeerSockets; // host only: PUID -> client socket
static std::vector<SOCKET> g_hostClients;       // host only: all accepted client sockets
static SOCKET g_clientSocket = INVALID_SOCKET;  // client only: socket to host
static std::mutex g_sendMutex;

static std::string CopyFixedStr(const char* src, size_t maxLen) {
    char tmp[64]{};
    size_t n = maxLen < sizeof(tmp) - 1 ? maxLen : sizeof(tmp) - 1;
    memcpy(tmp, src, n);
    tmp[n] = '\0';
    return std::string(tmp);
}

static void SetFixedStr(char* dst, size_t dstSize, const std::string& s) {
    memset(dst, 0, dstSize);
    size_t n = s.size() < dstSize - 1 ? s.size() : dstSize - 1;
    if (n > 0) memcpy(dst, s.data(), n);
}

static void ResolveEosHelpers() {
    if (g_puidToString && g_puidFromString) return;
    HMODULE eos = GetModuleHandleW(L"EOSSDK-Win32-Shipping.dll");
    if (!eos) return;
    if (!g_puidToString) {
        g_puidToString = reinterpret_cast<Fn_EOS_ProductUserId_ToString>(
            GetProcAddress(eos, "_EOS_ProductUserId_ToString@12"));
    }
    if (!g_puidFromString) {
        g_puidFromString = reinterpret_cast<Fn_EOS_ProductUserId_FromString>(
            GetProcAddress(eos, "_EOS_ProductUserId_FromString@4"));
    }
}

static std::string PuidToStr(EOS_ProductUserId puid) {
    if (!puid) return {};
    ResolveEosHelpers();
    if (!g_puidToString) return {};
    char buf[64]{};
    int32_t len = sizeof(buf);
    if (g_puidToString(puid, buf, &len) == EOS_Success && buf[0] != '\0') {
        return std::string(buf);
    }
    return {};
}

static EOS_ProductUserId StrToPuid(const std::string& s) {
    if (s.empty()) return nullptr;
    ResolveEosHelpers();
    if (!g_puidFromString) return nullptr;
    return g_puidFromString(s.c_str());
}

static bool SendAll(SOCKET s, const void* data, size_t len) {
    const uint8_t* ptr = static_cast<const uint8_t*>(data);
    while (len > 0) {
        int sent = send(s, reinterpret_cast<const char*>(ptr), static_cast<int>(len), 0);
        if (sent <= 0) return false;
        ptr += sent;
        len -= static_cast<size_t>(sent);
    }
    return true;
}

static bool RecvAll(SOCKET s, void* data, size_t len) {
    uint8_t* ptr = static_cast<uint8_t*>(data);
    while (len > 0) {
        int got = recv(s, reinterpret_cast<char*>(ptr), static_cast<int>(len), 0);
        if (got <= 0) return false;
        ptr += got;
        len -= static_cast<size_t>(got);
    }
    return true;
}

static bool SendWireFrame(SOCKET s, const WireHeader& hdr, const void* payload) {
    if (s == INVALID_SOCKET) return false;
    std::lock_guard<std::mutex> lock(g_sendMutex);
    if (!SendAll(s, &hdr, sizeof(hdr))) return false;
    if (hdr.payloadLen > 0 && payload != nullptr) {
        if (!SendAll(s, payload, hdr.payloadLen)) return false;
    }
    return true;
}

static void SendHelloToSocket(SOCKET s, const std::string& puid) {
    if (s == INVALID_SOCKET || puid.empty()) return;
    WireHeader hdr{};
    hdr.magic = WIRE_MAGIC;
    hdr.type = MSG_HELLO;
    SetFixedStr(hdr.senderPuid, sizeof(hdr.senderPuid), puid);
    SendWireFrame(s, hdr, nullptr);
}

static void RegisterLocalPuid(EOS_ProductUserId puid) {
    if (!puid) return;
    std::string s = PuidToStr(puid);
    if (s.empty()) return;

    bool changed = false;
    {
        std::lock_guard<std::mutex> lock(g_puidMutex);
        if (g_localPuid != s) {
            g_localPuid = s;
            g_localPuidHandle = puid;
            changed = true;
        }
    }
    if (changed) {
        BridgeLog("Captured local PUID: %s", s.c_str());
        if (g_cfg.isHost) {
            std::vector<SOCKET> clients;
            {
                std::lock_guard<std::mutex> lock(g_peerMutex);
                clients = g_hostClients;
            }
            for (SOCKET cs : clients) {
                SendHelloToSocket(cs, s);
            }
        } else {
            SOCKET cs = INVALID_SOCKET;
            {
                std::lock_guard<std::mutex> lock(g_peerMutex);
                cs = g_clientSocket;
            }
            if (cs != INVALID_SOCKET) SendHelloToSocket(cs, s);
        }
    }
}

static void RegisterRemotePeer(const std::string& puid, const std::string& socketName) {
    if (puid.empty()) return;
    bool isNew = false;
    {
        std::lock_guard<std::mutex> lock(g_peerMutex);
        if (g_lanPeers.insert(puid).second) isNew = true;
    }
    if (isNew) {
        BridgeLog("LAN peer mapped: %s", puid.c_str());
    }
    if (!socketName.empty()) {
        std::lock_guard<std::mutex> lock(g_notifyMutex);
        std::string key = puid + "|" + socketName;
        if (g_notifiedPeers.insert(key).second) {
            g_pendingNotifies.push_back({puid, socketName});
        }
    }
}

static void RemoveRemotePeer(const std::string& puid) {
    if (puid.empty()) return;
    {
        std::lock_guard<std::mutex> lock(g_peerMutex);
        g_lanPeers.erase(puid);
        g_hostPeerSockets.erase(puid);
    }
    {
        std::lock_guard<std::mutex> lock(g_notifyMutex);
        for (auto it = g_notifiedPeers.begin(); it != g_notifiedPeers.end();) {
            if (it->rfind(puid + "|", 0) == 0) it = g_notifiedPeers.erase(it);
            else ++it;
        }
    }
    BridgeLog("LAN peer disconnected: %s", puid.c_str());
}

static void FlushPendingNotifies() {
    std::deque<PendingNotify> todo;
    std::vector<ConnNotifyEntry> listeners;
    {
        std::lock_guard<std::mutex> lock(g_notifyMutex);
        if (g_pendingNotifies.empty() || g_connNotifiers.empty()) return;
        todo.swap(g_pendingNotifies);
        listeners = g_connNotifiers;
    }

    EOS_ProductUserId localH = nullptr;
    {
        std::lock_guard<std::mutex> lock(g_puidMutex);
        localH = g_localPuidHandle;
    }
    if (!localH) return;

    for (const auto& req : todo) {
        EOS_ProductUserId remoteH = StrToPuid(req.remotePuid);
        if (!remoteH) continue;
        EOS_P2P_SocketId sock{};
        sock.ApiVersion = 1;
        SetFixedStr(sock.SocketName, sizeof(sock.SocketName), req.socketName);
        for (const auto& entry : listeners) {
            if (entry.hasSocketFilter && strcmp(entry.socketId.SocketName, sock.SocketName) != 0) {
                continue;
            }
            EOS_P2P_OnIncomingConnectionRequestInfo info{};
            info.ClientData = entry.clientData;
            info.LocalUserId = entry.localUserId ? entry.localUserId : localH;
            info.RemoteUserId = remoteH;
            info.SocketId = &sock;
            BridgeLog("Firing incoming connection request for LAN peer %s socket=%s", req.remotePuid.c_str(), sock.SocketName);
            entry.callback(&info);
        }
    }
}

static bool IsPeerOnLan(const std::string& puid) {
    if (puid.empty()) return false;
    std::lock_guard<std::mutex> lock(g_peerMutex);
    return g_lanPeers.find(puid) != g_lanPeers.end();
}

static void QueueIncomingData(const WireHeader& hdr, std::vector<uint8_t>&& payload) {
    std::string sender = CopyFixedStr(hdr.senderPuid, sizeof(hdr.senderPuid));
    std::string sockName = CopyFixedStr(hdr.socketName, sizeof(hdr.socketName));
    RegisterRemotePeer(sender, sockName);

    {
        std::lock_guard<std::mutex> lock(g_rxMutex);
        if (g_rxQueue.size() < 4096) {
            g_rxQueue.push_back({std::move(sender), std::move(sockName), hdr.channel, std::move(payload)});
        }
    }
    uint64_t cnt = ++g_rxLan;
    if (cnt % 500 == 0) {
        BridgeLog("Stats: TX_LAN=%llu RX_LAN=%llu TX_EOS=%llu RX_EOS=%llu",
                  (unsigned long long)g_txLan.load(),
                  (unsigned long long)g_rxLan.load(),
                  (unsigned long long)g_txEos.load(),
                  (unsigned long long)g_rxEos.load());
    }
}

// ============================================================================
// Network Threads (Host TCP Server + UDP Discovery | Client TCP + Auto-Discover)
// ============================================================================
static void SetLowLatency(SOCKET s) {
    int one = 1;
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&one), sizeof(one));
    int bufSz = 262144;
    setsockopt(s, SOL_SOCKET, SO_RCVBUF, reinterpret_cast<const char*>(&bufSz), sizeof(bufSz));
    setsockopt(s, SOL_SOCKET, SO_SNDBUF, reinterpret_cast<const char*>(&bufSz), sizeof(bufSz));
    // Fast TCP keepalive (3s idle, 1s retry) for quick disconnect detection
    setsockopt(s, SOL_SOCKET, SO_KEEPALIVE, reinterpret_cast<const char*>(&one), sizeof(one));
    BridgeTcpKeepAlive ka{1, 3000, 1000};
    DWORD bytesRet = 0;
    WSAIoctl(s, SIO_KEEPALIVE_VALS, &ka, sizeof(ka), nullptr, 0, &bytesRet, nullptr, nullptr);
}

static void HostClientReaderThread(SOCKET cs) {
    std::string peerPuid;
    std::string localPuid;
    {
        std::lock_guard<std::mutex> lock(g_puidMutex);
        localPuid = g_localPuid;
    }
    if (!localPuid.empty()) SendHelloToSocket(cs, localPuid);

    // Send HELLO for any already-connected peers to this newcomer
    {
        std::lock_guard<std::mutex> lock(g_peerMutex);
        for (const auto& kv : g_hostPeerSockets) {
            if (kv.second != cs) SendHelloToSocket(cs, kv.first);
        }
    }

    while (g_running.load()) {
        WireHeader hdr{};
        if (!RecvAll(cs, &hdr, sizeof(hdr))) break;
        if (hdr.magic != WIRE_MAGIC || hdr.payloadLen > MAX_PAYLOAD) break;

        std::vector<uint8_t> payload;
        if (hdr.payloadLen > 0) {
            payload.resize(hdr.payloadLen);
            if (!RecvAll(cs, payload.data(), hdr.payloadLen)) break;
        }

        if (hdr.type == MSG_PING) {
            WireHeader pong = hdr;
            pong.type = MSG_PONG;
            SendWireFrame(cs, pong, payload.empty() ? nullptr : payload.data());
            continue;
        }

        std::string sender = CopyFixedStr(hdr.senderPuid, sizeof(hdr.senderPuid));
        std::string target = CopyFixedStr(hdr.targetPuid, sizeof(hdr.targetPuid));

        if (hdr.type == MSG_HELLO && !sender.empty()) {
            peerPuid = sender;
            std::vector<SOCKET> others;
            {
                std::lock_guard<std::mutex> lock(g_peerMutex);
                g_hostPeerSockets[sender] = cs;
                for (SOCKET o : g_hostClients) {
                    if (o != cs) others.push_back(o);
                }
            }
            RegisterRemotePeer(sender, "");
            BridgeLog("Host registered client PUID=%s", sender.c_str());
            for (SOCKET o : others) SendWireFrame(o, hdr, nullptr);
            continue;
        }

        if (hdr.type == MSG_DATA) {
            std::string myPuid;
            {
                std::lock_guard<std::mutex> lock(g_puidMutex);
                myPuid = g_localPuid;
            }
            if (target.empty() || target == myPuid) {
                QueueIncomingData(hdr, std::move(payload));
            } else {
                // Relay to another client (supports 3-4 players through Host!)
                SOCKET dst = INVALID_SOCKET;
                {
                    std::lock_guard<std::mutex> lock(g_peerMutex);
                    auto it = g_hostPeerSockets.find(target);
                    if (it != g_hostPeerSockets.end()) dst = it->second;
                }
                if (dst != INVALID_SOCKET) {
                    SendWireFrame(dst, hdr, payload.empty() ? nullptr : payload.data());
                }
            }
        }
    }

    // Cleanup client socket
    std::vector<SOCKET> notifyLeft;
    {
        std::lock_guard<std::mutex> lock(g_peerMutex);
        for (auto it = g_hostClients.begin(); it != g_hostClients.end();) {
            if (*it == cs) it = g_hostClients.erase(it);
            else ++it;
        }
        notifyLeft = g_hostClients;
    }
    closesocket(cs);

    if (!peerPuid.empty()) {
        RemoveRemotePeer(peerPuid);
        WireHeader left{};
        left.magic = WIRE_MAGIC;
        left.type = MSG_PEER_LEFT;
        SetFixedStr(left.senderPuid, sizeof(left.senderPuid), peerPuid);
        for (SOCKET o : notifyLeft) SendWireFrame(o, left, nullptr);
    }
}

static void HostUdpDiscoveryThread() {
    SOCKET u = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (u == INVALID_SOCKET) return;
    int reuse = 1;
    setsockopt(u, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&reuse), sizeof(reuse));

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons(static_cast<u_short>(g_cfg.port + 1));
    if (bind(u, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        closesocket(u);
        BridgeLog("UDP discovery bind failed on port %u", (unsigned)(g_cfg.port + 1));
        return;
    }

    DWORD tv = 500;
    setsockopt(u, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&tv), sizeof(tv));
    BridgeLog("UDP Wi-Fi discovery listening on port %u", (unsigned)(g_cfg.port + 1));

    char buf[128];
    char reply[64];
    snprintf(reply, sizeof(reply), "ISAAC_LAN_HERE:%u", (unsigned)g_cfg.port);
    while (g_running.load()) {
        sockaddr_in from{};
        int fromLen = sizeof(from);
        int got = recvfrom(u, buf, sizeof(buf) - 1, 0, reinterpret_cast<sockaddr*>(&from), &fromLen);
        if (got > 0) {
            buf[got] = '\0';
            if (strncmp(buf, "ISAAC_LAN_DISCOVER", 18) == 0) {
                sendto(u, reply, (int)strlen(reply), 0, reinterpret_cast<sockaddr*>(&from), fromLen);
            }
        }
    }
    closesocket(u);
}

static void HostServerThread() {
    std::thread(HostUdpDiscoveryThread).detach();

    SOCKET srv = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (srv == INVALID_SOCKET) {
        BridgeLog("Host socket() failed: %d", WSAGetLastError());
        return;
    }
    int reuse = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&reuse), sizeof(reuse));

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons(g_cfg.port);
    if (bind(srv, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0 || listen(srv, 8) != 0) {
        BridgeLog("Host bind/listen failed on TCP port %u (err=%d)", (unsigned)g_cfg.port, WSAGetLastError());
        closesocket(srv);
        return;
    }
    BridgeLog("Host TCP listening on 0.0.0.0:%u (ready for Wi-Fi LAN / Porthole)", (unsigned)g_cfg.port);

    while (g_running.load()) {
        sockaddr_in caddr{};
        int clen = sizeof(caddr);
        SOCKET cs = accept(srv, reinterpret_cast<sockaddr*>(&caddr), &clen);
        if (cs == INVALID_SOCKET) {
            if (!g_running.load()) break;
            Sleep(50);
            continue;
        }
        SetLowLatency(cs);
        char ipStr[64]{};
        inet_ntop(AF_INET, &caddr.sin_addr, ipStr, sizeof(ipStr));
        BridgeLog("Host accepted TCP client from %s:%u", ipStr, (unsigned)ntohs(caddr.sin_port));
        {
            std::lock_guard<std::mutex> lock(g_peerMutex);
            g_hostClients.push_back(cs);
        }
        std::thread(HostClientReaderThread, cs).detach();
    }
    closesocket(srv);
}

static std::string DiscoverHostOnWifi(uint16_t port) {
    const char* msg = "ISAAC_LAN_DISCOVER";
    const int msgLen = (int)strlen(msg);
    const u_short discPort = htons(static_cast<u_short>(port + 1));

    struct IfaceEntry {
        ULONG ip;
        ULONG bcast;
    };
    std::vector<IfaceEntry> ifaces;

    SOCKET probe = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (probe != INVALID_SOCKET) {
        INTERFACE_INFO ifList[32]{};
        DWORD bytesRet = 0;
        if (WSAIoctl(probe, SIO_GET_INTERFACE_LIST, nullptr, 0,
                     ifList, sizeof(ifList), &bytesRet, nullptr, nullptr) == 0) {
            size_t count = bytesRet / sizeof(INTERFACE_INFO);
            for (size_t i = 0; i < count; ++i) {
                const ULONG flags = ifList[i].iiFlags;
                if (!(flags & IFF_UP) || (flags & IFF_LOOPBACK)) continue;
                ULONG ip = ifList[i].iiAddress.AddressIn.sin_addr.s_addr;
                ULONG mask = ifList[i].iiNetmask.AddressIn.sin_addr.s_addr;
                if (ip == 0) continue;
                ULONG directed = (mask != 0 && mask != 0xFFFFFFFFUL)
                    ? ((ip & mask) | (~mask))
                    : INADDR_BROADCAST;
                ifaces.push_back({ip, directed});
            }
        }
        closesocket(probe);
    }

    std::vector<SOCKET> socks;
    auto sendProbe = [&](SOCKET s, ULONG destAddr) {
        sockaddr_in dst{};
        dst.sin_family = AF_INET;
        dst.sin_addr.s_addr = destAddr;
        dst.sin_port = discPort;
        sendto(s, msg, msgLen, 0, reinterpret_cast<sockaddr*>(&dst), sizeof(dst));
    };

    // Per-interface sockets cover Wi-Fi, Ethernet, Porthole Virtual LAN, Radmin VPN, Tailscale
    for (const auto& entry : ifaces) {
        SOCKET u = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (u == INVALID_SOCKET) continue;
        int bcast = 1;
        setsockopt(u, SOL_SOCKET, SO_BROADCAST, reinterpret_cast<const char*>(&bcast), sizeof(bcast));
        sockaddr_in bindAddr{};
        bindAddr.sin_family = AF_INET;
        bindAddr.sin_addr.s_addr = entry.ip;
        bindAddr.sin_port = 0;
        if (bind(u, reinterpret_cast<sockaddr*>(&bindAddr), sizeof(bindAddr)) != 0) {
            closesocket(u);
            continue;
        }
        sendProbe(u, INADDR_BROADCAST);
        if (entry.bcast != INADDR_BROADCAST) {
            sendProbe(u, entry.bcast);
        }
        socks.push_back(u);
    }

    // Unbound fallback socket
    SOCKET fallback = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fallback != INVALID_SOCKET) {
        int bcast = 1;
        setsockopt(fallback, SOL_SOCKET, SO_BROADCAST, reinterpret_cast<const char*>(&bcast), sizeof(bcast));
        sendProbe(fallback, INADDR_BROADCAST);
        socks.push_back(fallback);
    }

    std::string found;
    if (!socks.empty()) {
        const ULONGLONG deadline = GetTickCount64() + 600ULL;
        while (found.empty()) {
            ULONGLONG now = GetTickCount64();
            if (now >= deadline) break;
            ULONGLONG rem = deadline - now;

            fd_set readSet;
            FD_ZERO(&readSet);
            SOCKET maxFd = 0;
            for (SOCKET s : socks) {
                FD_SET(s, &readSet);
                if (s > maxFd) maxFd = s;
            }
            timeval tv{};
            tv.tv_sec = static_cast<long>(rem / 1000ULL);
            tv.tv_usec = static_cast<long>((rem % 1000ULL) * 1000ULL);
            int ready = select(static_cast<int>(maxFd + 1), &readSet, nullptr, nullptr, &tv);
            if (ready <= 0) break;

            for (SOCKET s : socks) {
                if (!FD_ISSET(s, &readSet)) continue;
                char buf[128];
                sockaddr_in from{};
                int fromLen = sizeof(from);
                int got = recvfrom(s, buf, sizeof(buf) - 1, 0, reinterpret_cast<sockaddr*>(&from), &fromLen);
                if (got > 0) {
                    buf[got] = '\0';
                    if (strncmp(buf, "ISAAC_LAN_HERE:", 15) == 0) {
                        char ipStr[64]{};
                        inet_ntop(AF_INET, &from.sin_addr, ipStr, sizeof(ipStr));
                        found = std::string(ipStr);
                        break;
                    }
                }
            }
        }
    }

    for (SOCKET s : socks) {
        closesocket(s);
    }
    return found;
}

static void ClientLoopThread() {
    while (g_running.load()) {
        std::string targetIp = g_cfg.hostAddress;
        if (_stricmp(targetIp.c_str(), "auto") == 0) {
            targetIp = DiscoverHostOnWifi(g_cfg.port);
            if (targetIp.empty()) {
                Sleep(800);
                continue;
            }
            BridgeLog("Wi-Fi discovery found Host at %s:%u", targetIp.c_str(), (unsigned)g_cfg.port);
        }

        addrinfo hints{};
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        hints.ai_protocol = IPPROTO_TCP;
        char portStr[16];
        snprintf(portStr, sizeof(portStr), "%u", (unsigned)g_cfg.port);
        addrinfo* res = nullptr;
        if (getaddrinfo(targetIp.c_str(), portStr, &hints, &res) != 0 || !res) {
            Sleep(1200);
            continue;
        }

        SOCKET s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (s == INVALID_SOCKET) {
            freeaddrinfo(res);
            Sleep(1200);
            continue;
        }

        if (connect(s, res->ai_addr, (int)res->ai_addrlen) != 0) {
            freeaddrinfo(res);
            closesocket(s);
            Sleep(1200);
            continue;
        }
        freeaddrinfo(res);
        SetLowLatency(s);
        BridgeLog("Client connected to Host %s:%u", targetIp.c_str(), (unsigned)g_cfg.port);

        {
            std::lock_guard<std::mutex> lock(g_peerMutex);
            g_clientSocket = s;
        }

        std::string myPuid;
        {
            std::lock_guard<std::mutex> lock(g_puidMutex);
            myPuid = g_localPuid;
        }
        if (!myPuid.empty()) SendHelloToSocket(s, myPuid);
        ResetLinkMetrics();
        if (g_qpcFreq.QuadPart == 0) QueryPerformanceFrequency(&g_qpcFreq);

        auto alive = std::make_shared<std::atomic<bool>>(true);
        auto lastRxTick = std::make_shared<std::atomic<ULONGLONG>>(GetTickCount64());

        // 5s heartbeat PING + 12s dead-link watchdog
        std::thread([s, alive, lastRxTick]() {
            ULONGLONG lastPing = 0;
            while (alive->load() && g_running.load()) {
                Sleep(500);
                if (!alive->load() || !g_running.load()) break;
                ULONGLONG now = GetTickCount64();
                if (now - lastRxTick->load() > 12000ULL) {
                    BridgeLog("Heartbeat timeout (>12s), forcing reconnect...");
                    shutdown(s, SD_BOTH);
                    closesocket(s);
                    break;
                }
                if (now - lastPing >= 5000ULL) {
                    lastPing = now;
                    LARGE_INTEGER qpc{};
                    QueryPerformanceCounter(&qpc);
                    WireHeader ping{};
                    ping.magic = WIRE_MAGIC;
                    ping.type = MSG_PING;
                    ping.payloadLen = sizeof(qpc);
                    if (!SendWireFrame(s, ping, &qpc)) {
                        shutdown(s, SD_BOTH);
                        break;
                    }
                }
            }
        }).detach();

        while (g_running.load()) {
            WireHeader hdr{};
            if (!RecvAll(s, &hdr, sizeof(hdr))) break;
            if (hdr.magic != WIRE_MAGIC || hdr.payloadLen > MAX_PAYLOAD) break;

            std::vector<uint8_t> payload;
            if (hdr.payloadLen > 0) {
                payload.resize(hdr.payloadLen);
                if (!RecvAll(s, payload.data(), hdr.payloadLen)) break;
            }
            lastRxTick->store(GetTickCount64());

            std::string sender = CopyFixedStr(hdr.senderPuid, sizeof(hdr.senderPuid));
            if (hdr.type == MSG_PING) {
                WireHeader pong = hdr;
                pong.type = MSG_PONG;
                SendWireFrame(s, pong, payload.empty() ? nullptr : payload.data());
            } else if (hdr.type == MSG_PONG) {
                if (payload.size() == sizeof(LARGE_INTEGER) && g_qpcFreq.QuadPart > 0) {
                    LARGE_INTEGER t0{}, t1{};
                    memcpy(&t0, payload.data(), sizeof(t0));
                    QueryPerformanceCounter(&t1);
                    double ms = (static_cast<double>(t1.QuadPart - t0.QuadPart) * 1000.0) / static_cast<double>(g_qpcFreq.QuadPart);
                    RecordRttSample(ms);
                }
            } else if (hdr.type == MSG_HELLO && !sender.empty()) {
                RegisterRemotePeer(sender, "");
            } else if (hdr.type == MSG_PEER_LEFT && !sender.empty()) {
                RemoveRemotePeer(sender);
            } else if (hdr.type == MSG_DATA) {
                QueueIncomingData(hdr, std::move(payload));
            }
        }

        alive->store(false);
        LogAndMaybeResetLinkQuality(true);
        BridgeLog("Client disconnected from Host %s:%u, retrying...", targetIp.c_str(), (unsigned)g_cfg.port);
        {
            std::lock_guard<std::mutex> lock(g_peerMutex);
            g_clientSocket = INVALID_SOCKET;
            g_lanPeers.clear();
        }
        closesocket(s);
        Sleep(1000);
    }
}

// ============================================================================
// EOS P2P Hooks
// ============================================================================
static EOS_EResult __stdcall Hook_EOS_P2P_SendPacket(EOS_HP2P handle, const EOS_P2P_SendPacketOptions* opt) {
    if (opt) {
        if (opt->LocalUserId) RegisterLocalPuid(opt->LocalUserId);
        if (opt->RemoteUserId && opt->Data && opt->DataLengthBytes <= MAX_PAYLOAD) {
            std::string remote = PuidToStr(opt->RemoteUserId);
            if (!remote.empty() && IsPeerOnLan(remote)) {
                std::string local;
                {
                    std::lock_guard<std::mutex> lock(g_puidMutex);
                    local = g_localPuid;
                }
                WireHeader hdr{};
                hdr.magic = WIRE_MAGIC;
                hdr.type = MSG_DATA;
                hdr.channel = opt->Channel;
                hdr.payloadLen = static_cast<uint16_t>(opt->DataLengthBytes);
                SetFixedStr(hdr.senderPuid, sizeof(hdr.senderPuid), local);
                SetFixedStr(hdr.targetPuid, sizeof(hdr.targetPuid), remote);
                if (opt->SocketId) {
                    SetFixedStr(hdr.socketName, sizeof(hdr.socketName), opt->SocketId->SocketName);
                }

                SOCKET dst = INVALID_SOCKET;
                {
                    std::lock_guard<std::mutex> lock(g_peerMutex);
                    if (g_cfg.isHost) {
                        auto it = g_hostPeerSockets.find(remote);
                        if (it != g_hostPeerSockets.end()) dst = it->second;
                    } else {
                        dst = g_clientSocket;
                    }
                }
                if (dst != INVALID_SOCKET && SendWireFrame(dst, hdr, opt->Data)) {
                    uint64_t cnt = ++g_txLan;
                    if (cnt == 1) {
                        BridgeLog("First packet sent over LAN to %s (ch=%u, len=%u)",
                                  remote.c_str(), (unsigned)opt->Channel, (unsigned)opt->DataLengthBytes);
                    }
                    return EOS_Success;
                }
            }
        }
    }
    if (!g_cfg.fallbackToEOS) return EOS_Success;
    ++g_txEos;
    return g_realSendPacket ? g_realSendPacket(handle, opt) : EOS_InvalidParameters;
}

static EOS_EResult __stdcall Hook_EOS_P2P_GetNextReceivedPacketSize(
    EOS_HP2P handle,
    const EOS_P2P_GetNextReceivedPacketSizeOptions* opt,
    uint32_t* outSize)
{
    if (opt && opt->LocalUserId) RegisterLocalPuid(opt->LocalUserId);
    FlushPendingNotifies();

    if (outSize) {
        std::lock_guard<std::mutex> lock(g_rxMutex);
        for (const auto& pkt : g_rxQueue) {
            if (!opt || !opt->RequestedChannel || pkt.channel == *opt->RequestedChannel) {
                *outSize = static_cast<uint32_t>(pkt.data.size());
                return EOS_Success;
            }
        }
    }
    return g_realGetNextSize ? g_realGetNextSize(handle, opt, outSize) : EOS_NotFound;
}

static EOS_EResult __stdcall Hook_EOS_P2P_ReceivePacket(
    EOS_HP2P handle,
    const EOS_P2P_ReceivePacketOptions* opt,
    EOS_ProductUserId* outPeerId,
    EOS_P2P_SocketId* outSocketId,
    uint8_t* outChannel,
    void* outData,
    uint32_t* outBytesWritten)
{
    if (opt && opt->LocalUserId) RegisterLocalPuid(opt->LocalUserId);

    {
        std::lock_guard<std::mutex> lock(g_rxMutex);
        for (auto it = g_rxQueue.begin(); it != g_rxQueue.end(); ++it) {
            if (!opt || !opt->RequestedChannel || it->channel == *opt->RequestedChannel) {
                EOS_ProductUserId peerH = StrToPuid(it->senderPuid);
                uint32_t maxSz = opt ? opt->MaxDataSizeBytes : static_cast<uint32_t>(it->data.size());
                uint32_t copyLen = static_cast<uint32_t>(it->data.size());
                if (copyLen > maxSz) copyLen = maxSz;

                if (outPeerId) *outPeerId = peerH;
                if (outSocketId) {
                    outSocketId->ApiVersion = 1;
                    SetFixedStr(outSocketId->SocketName, sizeof(outSocketId->SocketName), it->socketName);
                }
                if (outChannel) *outChannel = it->channel;
                if (outData && copyLen > 0) memcpy(outData, it->data.data(), copyLen);
                if (outBytesWritten) *outBytesWritten = copyLen;

                g_rxQueue.erase(it);
                return EOS_Success;
            }
        }
    }

    EOS_EResult res = g_realReceivePacket
        ? g_realReceivePacket(handle, opt, outPeerId, outSocketId, outChannel, outData, outBytesWritten)
        : EOS_NotFound;
    if (res == EOS_Success) ++g_rxEos;
    return res;
}

static EOS_EResult __stdcall Hook_EOS_P2P_AcceptConnection(EOS_HP2P handle, const EOS_P2P_AcceptConnectionOptions* opt) {
    if (opt && opt->LocalUserId) RegisterLocalPuid(opt->LocalUserId);
    if (opt && opt->RemoteUserId) {
        std::string remote = PuidToStr(opt->RemoteUserId);
        if (IsPeerOnLan(remote)) {
            BridgeLog("Accepted LAN connection for peer %s", remote.c_str());
        }
    }
    return g_realAcceptConn ? g_realAcceptConn(handle, opt) : EOS_Success;
}

static EOS_NotificationId __stdcall Hook_EOS_P2P_AddNotifyPeerConnectionRequest(
    EOS_HP2P handle,
    const EOS_P2P_AddNotifyPeerConnectionRequestOptions* opt,
    void* clientData,
    EOS_P2P_OnIncomingConnectionRequestCallback cb)
{
    if (opt && opt->LocalUserId) RegisterLocalPuid(opt->LocalUserId);
    EOS_NotificationId id = g_realAddNotifyConn
        ? g_realAddNotifyConn(handle, opt, clientData, cb)
        : 0;
    if (cb) {
        ConnNotifyEntry entry{};
        entry.id = id;
        entry.localUserId = opt ? opt->LocalUserId : nullptr;
        entry.hasSocketFilter = (opt && opt->SocketId != nullptr);
        if (entry.hasSocketFilter) entry.socketId = *opt->SocketId;
        entry.clientData = clientData;
        entry.callback = cb;
        std::lock_guard<std::mutex> lock(g_notifyMutex);
        g_connNotifiers.push_back(entry);
    }
    return id;
}

static void __stdcall Hook_EOS_P2P_RemoveNotifyPeerConnectionRequest(EOS_HP2P handle, EOS_NotificationId id) {
    {
        std::lock_guard<std::mutex> lock(g_notifyMutex);
        for (auto it = g_connNotifiers.begin(); it != g_connNotifiers.end();) {
            if (it->id == id) it = g_connNotifiers.erase(it);
            else ++it;
        }
    }
    if (g_realRemoveNotifyConn) g_realRemoveNotifyConn(handle, id);
}

static void __stdcall Hook_EOS_Platform_Tick(EOS_HPlatform handle) {
    FlushPendingNotifies();
    if (g_realPlatformTick) g_realPlatformTick(handle);
}

// ============================================================================
// PE32 IAT Hook Installer (zero hardcoded RVAs — survives game updates!)
// ============================================================================
static bool PatchIATSlot(void** slot, void* newFn, void** outOrig) {
    DWORD oldProt = 0;
    if (!VirtualProtect(slot, sizeof(void*), PAGE_READWRITE, &oldProt)) return false;
    if (outOrig && *outOrig == nullptr) *outOrig = *slot;
    *slot = newFn;
    VirtualProtect(slot, sizeof(void*), oldProt, &oldProt);
    return true;
}

static int InstallEosIATHooks() {
    uintptr_t base = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
    auto dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    if (!dos || dos->e_magic != IMAGE_DOS_SIGNATURE) return 0;
    auto nt = reinterpret_cast<const IMAGE_NT_HEADERS32*>(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return 0;

    const auto& impDir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (impDir.VirtualAddress == 0) return 0;

    int hooked = 0;
    auto desc = reinterpret_cast<const IMAGE_IMPORT_DESCRIPTOR*>(base + impDir.VirtualAddress);
    for (; desc->Name != 0; ++desc) {
        const char* dllName = reinterpret_cast<const char*>(base + desc->Name);
        if (_stricmp(dllName, "EOSSDK-Win32-Shipping.dll") != 0) continue;

        auto origThunk = reinterpret_cast<const IMAGE_THUNK_DATA32*>(
            base + (desc->OriginalFirstThunk ? desc->OriginalFirstThunk : desc->FirstThunk));
        auto iatThunk = reinterpret_cast<IMAGE_THUNK_DATA32*>(base + desc->FirstThunk);

        for (; origThunk->u1.AddressOfData != 0; ++origThunk, ++iatThunk) {
            if (IMAGE_SNAP_BY_ORDINAL32(origThunk->u1.Ordinal)) continue;
            auto impName = reinterpret_cast<const IMAGE_IMPORT_BY_NAME*>(base + origThunk->u1.AddressOfData);
            const char* fnName = reinterpret_cast<const char*>(impName->Name);
            void** slot = reinterpret_cast<void**>(&iatThunk->u1.Function);

            if (strcmp(fnName, "_EOS_P2P_SendPacket@8") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_SendPacket, (void**)&g_realSendPacket)) ++hooked;
            } else if (strcmp(fnName, "_EOS_P2P_GetNextReceivedPacketSize@12") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_GetNextReceivedPacketSize, (void**)&g_realGetNextSize)) ++hooked;
            } else if (strcmp(fnName, "_EOS_P2P_ReceivePacket@28") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_ReceivePacket, (void**)&g_realReceivePacket)) ++hooked;
            } else if (strcmp(fnName, "_EOS_P2P_AcceptConnection@8") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_AcceptConnection, (void**)&g_realAcceptConn)) ++hooked;
            } else if (strcmp(fnName, "_EOS_P2P_AddNotifyPeerConnectionRequest@16") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_AddNotifyPeerConnectionRequest, (void**)&g_realAddNotifyConn)) ++hooked;
            } else if (strcmp(fnName, "_EOS_P2P_RemoveNotifyPeerConnectionRequest@12") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_P2P_RemoveNotifyPeerConnectionRequest, (void**)&g_realRemoveNotifyConn)) ++hooked;
            } else if (strcmp(fnName, "_EOS_Platform_Tick@4") == 0) {
                if (PatchIATSlot(slot, (void*)Hook_EOS_Platform_Tick, (void**)&g_realPlatformTick)) ++hooked;
            }
        }
    }
    return hooked;
}

static BOOL CALLBACK InitBridgeCallback(PINIT_ONCE, PVOID, PVOID*) {
    wchar_t path[MAX_PATH];
    DWORD len = GetModuleFileNameW(nullptr, path, MAX_PATH);
    if (len == 0 || len >= MAX_PATH) return TRUE;

    const wchar_t* file = wcsrchr(path, L'\\');
    if (!file || _wcsicmp(file + 1, L"isaac-ng.exe") != 0) return TRUE;

    std::wstring exeDir(path, static_cast<size_t>(file - path));
    LoadConfig(exeDir);

    if (!g_cfg.enabled) {
        BridgeLog("Isaac LAN Bridge installed, currently DISABLED (Enabled=0 in isaac_lan_bridge.ini).");
        return TRUE;
    }

    WSADATA wsa{};
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        BridgeLog("WSAStartup failed: %d", WSAGetLastError());
        return TRUE;
    }
    g_wsaReady.store(true);

    ResolveEosHelpers();
    int hooked = InstallEosIATHooks();
    BridgeLog("Isaac LAN Bridge v2.0 ENABLED | role=%s port=%u host=%s fallbackEOS=%d | IAT hooked=%d/7",
              g_cfg.isHost ? "host" : "client",
              (unsigned)g_cfg.port,
              g_cfg.hostAddress.c_str(),
              g_cfg.fallbackToEOS ? 1 : 0,
              hooked);

    if (hooked == 0) {
        BridgeLog("WARNING: No EOSSDK IAT entries hooked — running vanilla.");
        return TRUE;
    }

    g_running.store(true);
    if (g_cfg.isHost) {
        std::thread(HostServerThread).detach();
    } else {
        std::thread(ClientLoopThread).detach();
    }
    return TRUE;
}

static void EnsureBridgeInitialized() {
    InitOnceExecuteOnce(&g_bridgeOnce, InitBridgeCallback, nullptr, nullptr);
}

BOOL WINAPI DllMain(HINSTANCE hinst, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hinst);
    } else if (reason == DLL_PROCESS_DETACH) {
        g_running.store(false);
    }
    return TRUE;
}

// ============================================================================
// Exported winmm.dll forwarders (matching winmm.def)
// ============================================================================
extern "C" {

BOOL WINAPI Mod_PlaySoundA(LPCSTR a, HMODULE b, DWORD c) {
    auto fn = RealWinmm<BOOL (WINAPI*)(LPCSTR, HMODULE, DWORD)>("PlaySoundA");
    return fn ? fn(a, b, c) : FALSE;
}
BOOL WINAPI Mod_PlaySoundW(LPCWSTR a, HMODULE b, DWORD c) {
    auto fn = RealWinmm<BOOL (WINAPI*)(LPCWSTR, HMODULE, DWORD)>("PlaySoundW");
    return fn ? fn(a, b, c) : FALSE;
}
MMRESULT WINAPI Mod_joyGetDevCapsA(UINT_PTR a, LPJOYCAPSA b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT_PTR, LPJOYCAPSA, UINT)>("joyGetDevCapsA");
    return fn ? fn(a, b, c) : MMSYSERR_NODRIVER;
}
MMRESULT WINAPI Mod_joyGetDevCapsW(UINT_PTR a, LPJOYCAPSW b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT_PTR, LPJOYCAPSW, UINT)>("joyGetDevCapsW");
    return fn ? fn(a, b, c) : MMSYSERR_NODRIVER;
}
UINT WINAPI Mod_joyGetNumDevs(void) {
    auto fn = RealWinmm<UINT (WINAPI*)(void)>("joyGetNumDevs");
    return fn ? fn() : 0;
}
MMRESULT WINAPI Mod_joyGetPos(UINT a, LPJOYINFO b) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT, LPJOYINFO)>("joyGetPos");
    return fn ? fn(a, b) : MMSYSERR_NODRIVER;
}
MMRESULT WINAPI Mod_joyGetPosEx(UINT a, LPJOYINFOEX b) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT, LPJOYINFOEX)>("joyGetPosEx");
    return fn ? fn(a, b) : MMSYSERR_NODRIVER;
}
MMRESULT WINAPI Mod_mixerClose(HMIXER a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXER)>("mixerClose");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerGetControlDetailsA(HMIXEROBJ a, LPMIXERCONTROLDETAILS b, DWORD c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXEROBJ, LPMIXERCONTROLDETAILS, DWORD)>("mixerGetControlDetailsA");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerGetDevCapsA(UINT_PTR a, LPMIXERCAPSA b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT_PTR, LPMIXERCAPSA, UINT)>("mixerGetDevCapsA");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerGetID(HMIXEROBJ a, UINT* b, DWORD c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXEROBJ, UINT*, DWORD)>("mixerGetID");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerGetLineControlsA(HMIXEROBJ a, LPMIXERLINECONTROLSA b, DWORD c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXEROBJ, LPMIXERLINECONTROLSA, DWORD)>("mixerGetLineControlsA");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerGetLineInfoA(HMIXEROBJ a, LPMIXERLINEA b, DWORD c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXEROBJ, LPMIXERLINEA, DWORD)>("mixerGetLineInfoA");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerOpen(LPHMIXER a, UINT b, DWORD_PTR c, DWORD_PTR d, DWORD e) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(LPHMIXER, UINT, DWORD_PTR, DWORD_PTR, DWORD)>("mixerOpen");
    return fn ? fn(a, b, c, d, e) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_mixerSetControlDetails(HMIXEROBJ a, LPMIXERCONTROLDETAILS b, DWORD c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HMIXEROBJ, LPMIXERCONTROLDETAILS, DWORD)>("mixerSetControlDetails");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_timeBeginPeriod(UINT a) {
    EnsureBridgeInitialized();
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT)>("timeBeginPeriod");
    return fn ? fn(a) : TIMERR_NOCANDO;
}
MMRESULT WINAPI Mod_timeEndPeriod(UINT a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT)>("timeEndPeriod");
    return fn ? fn(a) : TIMERR_NOCANDO;
}
MMRESULT WINAPI Mod_timeGetDevCaps(LPTIMECAPS a, UINT b) {
    EnsureBridgeInitialized();
    auto fn = RealWinmm<MMRESULT (WINAPI*)(LPTIMECAPS, UINT)>("timeGetDevCaps");
    return fn ? fn(a, b) : TIMERR_NOCANDO;
}
DWORD WINAPI Mod_timeGetTime(void) {
    EnsureBridgeInitialized();
    auto fn = RealWinmm<DWORD (WINAPI*)(void)>("timeGetTime");
    return fn ? fn() : 0;
}
MMRESULT WINAPI Mod_timeKillEvent(UINT a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT)>("timeKillEvent");
    return fn ? fn(a) : TIMERR_NOCANDO;
}
MMRESULT WINAPI Mod_timeSetEvent(UINT a, UINT b, LPTIMECALLBACK c, DWORD_PTR d, UINT e) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT, UINT, LPTIMECALLBACK, DWORD_PTR, UINT)>("timeSetEvent");
    return fn ? fn(a, b, c, d, e) : 0;
}
MMRESULT WINAPI Mod_waveInAddBuffer(HWAVEIN a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN, LPWAVEHDR, UINT)>("waveInAddBuffer");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInClose(HWAVEIN a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN)>("waveInClose");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInGetDevCapsW(UINT_PTR a, LPWAVEINCAPSW b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT_PTR, LPWAVEINCAPSW, UINT)>("waveInGetDevCapsW");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
UINT WINAPI Mod_waveInGetNumDevs(void) {
    auto fn = RealWinmm<UINT (WINAPI*)(void)>("waveInGetNumDevs");
    return fn ? fn() : 0;
}
MMRESULT WINAPI Mod_waveInMessage(HWAVEIN a, UINT b, DWORD_PTR c, DWORD_PTR d) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN, UINT, DWORD_PTR, DWORD_PTR)>("waveInMessage");
    return fn ? fn(a, b, c, d) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInOpen(LPHWAVEIN a, UINT b, LPCWAVEFORMATEX c, DWORD_PTR d, DWORD_PTR e, DWORD f) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(LPHWAVEIN, UINT, LPCWAVEFORMATEX, DWORD_PTR, DWORD_PTR, DWORD)>("waveInOpen");
    return fn ? fn(a, b, c, d, e, f) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInPrepareHeader(HWAVEIN a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN, LPWAVEHDR, UINT)>("waveInPrepareHeader");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInReset(HWAVEIN a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN)>("waveInReset");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInStart(HWAVEIN a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN)>("waveInStart");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInStop(HWAVEIN a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN)>("waveInStop");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveInUnprepareHeader(HWAVEIN a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEIN, LPWAVEHDR, UINT)>("waveInUnprepareHeader");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutClose(HWAVEOUT a) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEOUT)>("waveOutClose");
    return fn ? fn(a) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutGetDevCapsW(UINT_PTR a, LPWAVEOUTCAPSW b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(UINT_PTR, LPWAVEOUTCAPSW, UINT)>("waveOutGetDevCapsW");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
UINT WINAPI Mod_waveOutGetNumDevs(void) {
    auto fn = RealWinmm<UINT (WINAPI*)(void)>("waveOutGetNumDevs");
    return fn ? fn() : 0;
}
MMRESULT WINAPI Mod_waveOutMessage(HWAVEOUT a, UINT b, DWORD_PTR c, DWORD_PTR d) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEOUT, UINT, DWORD_PTR, DWORD_PTR)>("waveOutMessage");
    return fn ? fn(a, b, c, d) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutOpen(LPHWAVEOUT a, UINT b, LPCWAVEFORMATEX c, DWORD_PTR d, DWORD_PTR e, DWORD f) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(LPHWAVEOUT, UINT, LPCWAVEFORMATEX, DWORD_PTR, DWORD_PTR, DWORD)>("waveOutOpen");
    return fn ? fn(a, b, c, d, e, f) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutPrepareHeader(HWAVEOUT a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEOUT, LPWAVEHDR, UINT)>("waveOutPrepareHeader");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutUnprepareHeader(HWAVEOUT a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEOUT, LPWAVEHDR, UINT)>("waveOutUnprepareHeader");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}
MMRESULT WINAPI Mod_waveOutWrite(HWAVEOUT a, LPWAVEHDR b, UINT c) {
    auto fn = RealWinmm<MMRESULT (WINAPI*)(HWAVEOUT, LPWAVEHDR, UINT)>("waveOutWrite");
    return fn ? fn(a, b, c) : MMSYSERR_ERROR;
}

} // extern "C"
