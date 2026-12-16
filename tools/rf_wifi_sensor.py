#!/usr/bin/env python3
import csv
import datetime
import json
import math
import os
import re
import subprocess
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RUST_ENDPOINTS = [
    "http://localhost:8080/rf-update",
    "http://localhost:8080/api/rf",
    "http://localhost:8080/rf"
]

DATA_DIR = "/home/rehan/lihua-rust/data"
JSON_OUT = os.path.join(DATA_DIR, "rf_detections.json")
CSV_OUT = os.path.join(DATA_DIR, "rf_baseline_log.csv")
os.makedirs(DATA_DIR, exist_ok=True)

CURRENT_SCENARIO = os.environ.get("RF_SCENARIO", "unlabeled_live").strip()

SHORT_WIN = deque(maxlen=12)
BASELINE_WIN = deque(maxlen=60)

LATEST_RF_STATE = {
    "active": True,
    "method": "WLANAPI_RAW_DBM",
    "ssid": "Mencari Wi-Fi...",
    "bssid": "-",
    "channel": "-",
    "radio_type": "-",
    "signal_pct": 0,
    "rssi_dbm_est": -100.0,
    "ema_signal": 0.0,
    "baseline_mean": 0.0,
    "delta_from_baseline": 0.0,
    "variance": 0.0,
    "std_dev": 0.0,
    "motion_state": "CALIBRATING",
    "confidence": 0.0,
    "scenario": CURRENT_SCENARIO,
    "targets": []
}

PS_STREAM_SCRIPT = r"""
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;

public class NativeWifiRssi {
    [DllImport("wlanapi.dll")]
    public static extern uint WlanOpenHandle(uint dwClientVersion, IntPtr pReserved, out uint pdwNegotiatedVersion, out IntPtr phClientHandle);

    [DllImport("wlanapi.dll")]
    public static extern uint WlanCloseHandle(IntPtr hClientHandle, IntPtr pReserved);

    [DllImport("wlanapi.dll")]
    public static extern uint WlanEnumInterfaces(IntPtr hClientHandle, IntPtr pReserved, out IntPtr ppInterfaceList);

    [DllImport("wlanapi.dll")]
    public static extern uint WlanQueryInterface(IntPtr hClientHandle, ref Guid pInterfaceGuid, uint OpCode, IntPtr pReserved, out uint pdwDataSize, out IntPtr ppData, out uint pWlanOpcodeValueType);

    [DllImport("wlanapi.dll")]
    public static extern void WlanFreeMemory(IntPtr pMemory);

    public static int GetRawRssi() {
        uint ver;
        IntPtr hClient = IntPtr.Zero;
        if (WlanOpenHandle(2, IntPtr.Zero, out ver, out hClient) != 0) return -999;
        IntPtr pList = IntPtr.Zero;
        try {
            if (WlanEnumInterfaces(hClient, IntPtr.Zero, out pList) != 0 || pList == IntPtr.Zero) return -999;
            int count = Marshal.ReadInt32(pList, 0);
            if (count <= 0) return -999;
            byte[] guidBytes = new byte[16];
            Marshal.Copy(IntPtr.Add(pList, 8), guidBytes, 0, 16);
            Guid ifaceGuid = new Guid(guidBytes);
            uint dataSize;
            IntPtr pData = IntPtr.Zero;
            uint valType;
            // 0x10000102 = wlan_intf_opcode_rssi (LONG dBm)
            uint res = WlanQueryInterface(hClient, ref ifaceGuid, 0x10000102, IntPtr.Zero, out dataSize, out pData, out valType);
            if (res == 0 && pData != IntPtr.Zero) {
                int rssi = Marshal.ReadInt32(pData);
                WlanFreeMemory(pData);
                return rssi;
            }
            return -999;
        } finally {
            if (pList != IntPtr.Zero) WlanFreeMemory(pList);
            if (hClient != IntPtr.Zero) WlanCloseHandle(hClient, IntPtr.Zero);
        }
    }
}
"@
while ($true) {
    $r = [NativeWifiRssi]::GetRawRssi()
    [Console]::Out.WriteLine($r)
    [Console]::Out.Flush()
    Start-Sleep -Milliseconds 500
}
"""

RAW_DBM_LOCK = threading.Lock()
LATEST_RAW_DBM = None

def start_native_rssi_stream():
    global LATEST_RAW_DBM
    ps_bin = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    if not os.path.exists(ps_bin):
        ps_bin = "powershell.exe"
    while True:
        try:
            proc = subprocess.Popen(
                [ps_bin, "-NoProfile", "-NonInteractive", "-Command", PS_STREAM_SCRIPT],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1
            )
            for line in proc.stdout:
                val_str = line.strip()
                if val_str:
                    try:
                        dbm = int(val_str)
                        if -110 <= dbm <= -10:
                            with RAW_DBM_LOCK:
                                LATEST_RAW_DBM = float(dbm)
                    except ValueError:
                        pass
            proc.wait(timeout=2)
        except Exception:
            pass
        time.sleep(2.0)

def get_cached_netsh_meta():
    for cmd in ["/mnt/c/Windows/System32/netsh.exe", "netsh.exe"]:
        try:
            out = subprocess.check_output(
                [cmd, "wlan", "show", "interfaces"],
                stderr=subprocess.DEVNULL,
                timeout=2.0
            ).decode("utf-8", errors="ignore")
            sig_m = re.search(r"^\s*Signal\s*:\s*(\d+)%", out, re.M)
            if sig_m:
                ssid_m = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
                bssid_m = re.search(r"^\s*BSSID\s*:\s*(.+)$", out, re.M)
                chan_m = re.search(r"^\s*Channel\s*:\s*(\d+)", out, re.M)
                radio_m = re.search(r"^\s*Radio type\s*:\s*(.+)$", out, re.M)
                return {
                    "ssid": ssid_m.group(1).strip() if ssid_m else "WiFi-Router",
                    "bssid": bssid_m.group(1).strip() if bssid_m else "-",
                    "channel": chan_m.group(1).strip() if chan_m else "-",
                    "radio_type": radio_m.group(1).strip() if radio_m else "-",
                    "signal_pct": int(sig_m.group(1))
                }
        except Exception:
            continue
    return None

def append_csv_log(row_dict):
    file_exists = os.path.exists(CSV_OUT) and os.path.getsize(CSV_OUT) > 0
    fields = [
        "timestamp_iso", "scenario", "method", "ssid", "channel", "radio_type",
        "signal_pct", "rssi_dbm_est", "ema_signal", "baseline_mean",
        "delta_from_baseline", "variance", "std_dev", "motion_state", "confidence"
    ]
    try:
        with open(CSV_OUT, "a", newline="", encoding="utf-8") as cf:
            writer = csv.DictWriter(cf, fieldnames=fields)
            if not file_exists:
                writer.writeheader()
            writer.writerow({k: row_dict.get(k, "") for k in fields})
    except Exception:
        pass

class RFStatusHandler(BaseHTTPRequestHandler):
    def _send_json(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send_json(204, {})

    def do_GET(self):
        self._send_json(200, {"rf": LATEST_RF_STATE})

    def do_POST(self):
        global CURRENT_SCENARIO
        if self.path.startswith("/scenario"):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                label = str(data.get("scenario", "")).strip()
                if label:
                    CURRENT_SCENARIO = label
                    if data.get("reset_baseline"):
                        SHORT_WIN.clear()
                        BASELINE_WIN.clear()
                    self._send_json(200, {"ok": True, "scenario": CURRENT_SCENARIO})
                    return
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return
        self._send_json(404, {"ok": False})

    def log_message(self, format, *args):
        pass

def sensor_loop():
    global LATEST_RF_STATE
    last_ssid = None
    ema_dbm = None
    alpha = 0.45
    meta_cache = {"ssid": "HUAWEI-5G", "bssid": "-", "channel": "-", "radio_type": "-", "signal_pct": 100}
    tick = 0

    while True:
        if tick % 8 == 0:
            fresh_meta = get_cached_netsh_meta()
            if fresh_meta:
                meta_cache = fresh_meta
        tick += 1

        with RAW_DBM_LOCK:
            raw_dbm = LATEST_RAW_DBM

        if raw_dbm is not None:
            method = "WLANAPI_RAW_DBM"
            dbm_val = raw_dbm
        else:
            method = "RSSI_NETSH_FALLBACK"
            dbm_val = round(-100.0 + (meta_cache["signal_pct"] / 2.0), 1)

        ssid = meta_cache["ssid"]
        if last_ssid is not None and ssid != last_ssid:
            SHORT_WIN.clear()
            BASELINE_WIN.clear()
            ema_dbm = None
            print(f"🔄 [RF AUTO-ROAM] Jaringan berpindah: {last_ssid} -> {ssid}", flush=True)
        last_ssid = ssid

        ema_dbm = dbm_val if ema_dbm is None else (alpha * dbm_val + (1.0 - alpha) * ema_dbm)
        SHORT_WIN.append(ema_dbm)

        sorted_win = sorted(SHORT_WIN)
        mid = len(sorted_win) // 2
        short_mean = sorted_win[mid] if len(sorted_win) % 2 == 1 else (sorted_win[mid - 1] + sorted_win[mid]) / 2.0
        abs_devs = sorted(abs(x - short_mean) for x in SHORT_WIN)
        mad = abs_devs[mid] if len(abs_devs) % 2 == 1 else (abs_devs[mid - 1] + abs_devs[mid]) / 2.0
        # Skala konsisten MAD -> estimasi robust std_dev & variance (tahan lonjakan 1-sampel)
        std_dev = 1.4826 * mad
        variance = std_dev ** 2

        if len(BASELINE_WIN) < 12 or variance < 0.25:
            BASELINE_WIN.append(ema_dbm)

        baseline_mean = sum(BASELINE_WIN) / len(BASELINE_WIN)
        delta_base = abs(short_mean - baseline_mean)

        # Ambang batas dalam satuan dBm asli (fluktuasi 5GHz saat ada gerakan: std >= 0.45 dBm atau delta >= 1.0 dBm)
        if len(SHORT_WIN) < 5:
            motion_state = "CALIBRATING"
            confidence = 0.0
        elif variance >= 0.22 or std_dev >= 0.47:
            motion_state = "MOTION_DETECTED"
            confidence = round(min(0.95, 0.55 + (std_dev / 2.5)), 2)
        elif delta_base >= 1.0 or variance >= 0.08:
            motion_state = "PRESENCE_STATIC"
            confidence = round(min(0.85, 0.45 + (delta_base / 3.5)), 2)
        else:
            motion_state = "EMPTY_BASELINE"
            confidence = round(max(0.50, 0.92 - variance), 2)

        targets = []
        if motion_state in ("MOTION_DETECTED", "PRESENCE_STATIC"):
            targets.append({
                "id": 1,
                "state": "DYNAMIC" if motion_state == "MOTION_DETECTED" else "STATIC",
                "confidence": confidence,
                "delta_dbm": round(delta_base, 2)
            })

        now_iso = datetime.datetime.now().isoformat(timespec="seconds")
        LATEST_RF_STATE = {
            "active": True,
            "method": method,
            "ssid": ssid,
            "bssid": meta_cache["bssid"],
            "channel": meta_cache["channel"],
            "radio_type": meta_cache["radio_type"],
            "signal_pct": meta_cache["signal_pct"],
            "rssi_dbm_est": round(dbm_val, 1),
            "ema_signal": round(ema_dbm, 3),
            "baseline_mean": round(baseline_mean, 3),
            "delta_from_baseline": round(delta_base, 3),
            "variance": round(variance, 4),
            "std_dev": round(std_dev, 4),
            "motion_state": motion_state,
            "confidence": confidence,
            "scenario": CURRENT_SCENARIO,
            "targets": targets
        }

        try:
            with open(JSON_OUT, "w", encoding="utf-8") as jf:
                json.dump(LATEST_RF_STATE, jf)
        except Exception:
            pass

        append_csv_log({**LATEST_RF_STATE, "timestamp_iso": now_iso})

        payload_bytes = json.dumps(LATEST_RF_STATE).encode("utf-8")
        for url in RUST_ENDPOINTS:
            try:
                req = urllib.request.Request(
                    url, data=payload_bytes,
                    headers={"Content-Type": "application/json"}, method="POST"
                )
                urllib.request.urlopen(req, timeout=0.6).close()
                break
            except Exception:
                continue

        print(
            f"📡 [RF:{method}] {ssid} (Ch {meta_cache['channel']}) | Raw={dbm_val:.1f}dBm ({meta_cache['signal_pct']}%) | "
            f"Var={variance:.3f} | Delta={delta_base:.2f}dB | State={motion_state} ({confidence})",
            flush=True
        )
        time.sleep(0.5)

if __name__ == "__main__":
    threading.Thread(target=start_native_rssi_stream, daemon=True).start()
    threading.Thread(target=sensor_loop, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", 8082), RFStatusHandler)
    print("🌐 RF Sensor Native dBm Stream aktif di http://localhost:8082/rf-status", flush=True)
    srv.serve_forever()
