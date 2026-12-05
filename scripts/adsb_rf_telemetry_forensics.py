#!/usr/bin/env python3
"""
Advanced ADS-B Physical-Layer RF & Aviation Telemetry Forensics:
- Measures per-frame RSSI (dBFS), SNR (dB), and Transponder CFO (kHz) from IQ bursts
- Computes Great-Circle & Slant Range (km) from receiver centroid
- Decodes TC=19 Vertical Rate (Climb/Descent ft/min) & Flight Phase
- Exports CSV report + 4-panel Forensic Dashboard PNG
"""
from __future__ import annotations
import csv, json, math
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

def decode_vertical_rate(hex_str: str) -> int | None:
    bits = [int(b) for h in hex_str for b in f"{int(h, 16):04b}"]
    if len(bits) < 88:
        return None
    tc = int("".join(map(str, bits[32:37])), 2)
    if tc != 19:
        return None
    vr_sign = bits[68]
    vr_val = int("".join(map(str, bits[69:78])), 2)
    if vr_val == 0:
        return None
    rate = (vr_val - 1) * 64
    return -rate if vr_sign else rate

def main() -> int:
    rep_dir = Path("/home/lts/Desktop/adsb/out_adsb/08_final_adsb_report")
    iq_path = Path("/home/lts/Desktop/adsb/out_adsb/05_full_102s/baseband_full_0hz.cf32")
    fs = 2400000.0

    data = json.loads((rep_dir / "adsb_all_frames.json").read_text(encoding="utf-8"))
    frames = data["frames"]
    aircraft = {ac["icao"]: ac for ac in data["aircraft"]}

    # Estimate receiver reference coordinate near London Heathrow (51.4700, -0.4543)
    rx_lat, rx_lon = 51.4700, -0.4543

    # Estimate baseline noise floor from quiet gaps
    with iq_path.open("rb") as f:
        sample_blk = np.fromfile(f, dtype=np.complex64, count=2400000)
    pwr_blk = np.abs(sample_blk) ** 2
    noise_floor_pwr = float(np.percentile(pwr_blk, 25))
    noise_dbfs = 10.0 * math.log10(max(noise_floor_pwr, 1e-30))

    ac_rf: dict[str, dict] = {}
    with iq_path.open("rb") as f:
        total_smp = iq_path.stat().st_size // 8
        for fr in frames:
            icao = fr["icao"]
            t_s = fr["time_s"]
            start_smp = max(0, int(round((t_s - 5e-6) * fs)))
            win_smp = int(round(125e-6 * fs))
            if start_smp + win_smp >= total_smp:
                continue
            f.seek(start_smp * 8)
            seg = np.fromfile(f, dtype=np.complex64, count=win_smp).astype(np.complex128)
            mag2 = np.abs(seg) ** 2
            high_mask = mag2 > np.percentile(mag2, 60)
            sig_pwr = float(np.mean(mag2[high_mask])) if np.any(high_mask) else float(np.mean(mag2))
            rssi_dbfs = 10.0 * math.log10(max(sig_pwr, 1e-30))
            snr_db = rssi_dbfs - noise_dbfs

            # Burst carrier frequency offset via FFT peak on squared envelope/carrier
            nfft = 4096
            spec = np.fft.fftshift(np.abs(np.fft.fft(seg * high_mask, n=nfft)))
            freqs = np.fft.fftshift(np.fft.fftfreq(nfft, d=1.0 / fs))
            cfo_khz = float(freqs[int(np.argmax(spec))]) / 1e3

            rec = ac_rf.setdefault(icao, {"rssi": [], "snr": [], "cfo": [], "vr": []})
            rec["rssi"].append(rssi_dbfs)
            rec["snr"].append(snr_db)
            rec["cfo"].append(cfo_khz)
            vr = decode_vertical_rate(fr["hex"])
            if vr is not None:
                rec["vr"].append(vr)

    rows = []
    for icao, ac in aircraft.items():
        rf = ac_rf.get(icao, {"rssi": [], "snr": [], "cfo": [], "vr": []})
        mean_rssi = round(float(np.mean(rf["rssi"])), 2) if rf["rssi"] else None
        mean_snr = round(float(np.mean(rf["snr"])), 2) if rf["snr"] else None
        med_cfo = round(float(np.median(rf["cfo"])), 2) if rf["cfo"] else None
        vr_fpm = int(round(float(np.median(rf["vr"])))) if rf["vr"] else None

        if vr_fpm is not None:
            phase = "CLIMBING" if vr_fpm > 300 else ("DESCENDING" if vr_fpm < -300 else "LEVEL_CRUISE")
        elif ac.get("altitude_ft") and ac["altitude_ft"] >= 25000:
            phase = "HIGH_CRUISE"
        else:
            phase = "UNKNOWN"

        dist_km = None
        if ac.get("last_lat") is not None and ac.get("last_lon") is not None:
            g_km = haversine_km(rx_lat, rx_lon, ac["last_lat"], ac["last_lon"])
            alt_km = (ac["altitude_ft"] or 0) * 0.0003048
            dist_km = round(math.hypot(g_km, alt_km), 1)

        rows.append({
            "icao": icao,
            "callsign": ac.get("callsign") or "",
            "frames": ac["exact_frames"] + ac["corrected_frames"],
            "mean_rssi_dbfs": mean_rssi,
            "mean_snr_db": mean_snr,
            "transponder_cfo_khz": med_cfo,
            "slant_range_km": dist_km,
            "altitude_ft": ac.get("altitude_ft"),
            "vertical_rate_fpm": vr_fpm,
            "flight_phase": phase,
            "speed_kt": ac.get("speed_kt"),
        })

    rows.sort(key=lambda r: (r["mean_snr_db"] is not None, r["mean_snr_db"]), reverse=True)
    csv_out = rep_dir / "adsb_rf_fingerprinting_forensics.csv"
    with csv_out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # 4-Panel Forensic Dashboard
    fig, axs = plt.subplots(2, 2, figsize=(13, 9.5), facecolor="#0b1320")
    for ax in axs.flat:
        ax.set_facecolor("#111c2e")
        ax.tick_params(colors="#94a3b8")
        ax.grid(True, linestyle="--", alpha=0.25, color="#64748b")

    # Panel 1: Slant Range vs SNR
    r_pts = [r for r in rows if r["slant_range_km"] is not None and r["mean_snr_db"] is not None]
    axs[0, 0].scatter([r["slant_range_km"] for r in r_pts], [r["mean_snr_db"] for r in r_pts], color="#38bdf8", s=55)
    for r in r_pts:
        axs[0, 0].annotate(r["callsign"] or r["icao"], (r["slant_range_km"], r["mean_snr_db"]), color="#e2e8f0", fontsize=8)
    axs[0, 0].set_title("1. Slant Range (km) vs. Received SNR (dB)", color="white", fontsize=11)
    axs[0, 0].set_xlabel("Slant Range from London/LHR (km)", color="#94a3b8")
    axs[0, 0].set_ylabel("Mean Burst SNR (dB)", color="#94a3b8")

    # Panel 2: Transponder Frequency Offset (Hardware Clock Drift)
    c_pts = [r for r in rows if r["transponder_cfo_khz"] is not None][:15]
    axs[0, 1].barh([r["callsign"] or r["icao"] for r in c_pts][::-1], [r["transponder_cfo_khz"] for r in c_pts][::-1], color="#f59e0b")
    axs[0, 1].axvline(0, color="white", lw=0.8)
    axs[0, 1].set_title("2. Transponder Oscillator Offset (CFO kHz)", color="white", fontsize=11)
    axs[0, 1].set_xlabel("Carrier Offset from 1090.000 MHz (kHz)", color="#94a3b8")

    # Panel 3: Packet Arrival Timeline
    times = [fr["time_s"] for fr in frames]
    axs[1, 0].hist(times, bins=34, color="#10b981", alpha=0.85, edgecolor="#0b1320")
    axs[1, 0].set_title("3. Mode-S Packet Arrival Density (102.09s Capture)", color="white", fontsize=11)
    axs[1, 0].set_xlabel("Capture Time (seconds)", color="#94a3b8")
    axs[1, 0].set_ylabel("Decoded Packets / 3s Bin", color="#94a3b8")

    # Panel 4: Altitude vs Speed Profile
    a_pts = [r for r in rows if r["altitude_ft"] is not None and r["speed_kt"] is not None]
    axs[1, 1].scatter([r["speed_kt"] for r in a_pts], [r["altitude_ft"] for r in a_pts], color="#f43f5e", s=55)
    for r in a_pts:
        axs[1, 1].annotate(r["callsign"] or r["icao"], (r["speed_kt"], r["altitude_ft"]), color="#e2e8f0", fontsize=8)
    axs[1, 1].set_title("4. Aircraft Ground Speed (kt) vs. Altitude (ft)", color="white", fontsize=11)
    axs[1, 1].set_xlabel("Ground Speed (knots)", color="#94a3b8")
    axs[1, 1].set_ylabel("Barometric Altitude (ft)", color="#94a3b8")

    fig.suptitle("SRL ADS-B Physical-Layer RF Fingerprinting & Aviation Telemetry Dashboard", color="white", fontsize=13.5, fontweight="bold")
    fig.tight_layout()
    png_out = rep_dir / "adsb_rf_forensics_dashboard.png"
    fig.savefig(png_out, dpi=180)
    plt.close(fig)

    print(f"Baseline Noise Floor: {noise_dbfs:.2f} dBFS | Saved CSV -> {csv_out} | Dashboard -> {png_out}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
