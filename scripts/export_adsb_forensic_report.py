#!/usr/bin/env python3
"""
SRL ADS-B Full Forensic Exporter (CSV + JSON + GeoJSON Flight Tracks)
Decodes all Mode-S / ADS-B CRC-24 verified frames from 2.4 MSPS 0Hz baseband IQ
and exports aircraft summary, frame-by-frame telemetry, and GeoJSON map tracks.
"""
from __future__ import annotations
import argparse, csv, json, math, time
from pathlib import Path
import numpy as np

CRC24_POLY = 0xFFF409
CHARSET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ##### ###############0123456789######"

def crc24_rem(bits: list[int]) -> int:
    rem = 0
    for b in bits:
        msb = (rem >> 23) & 1
        rem = ((rem << 1) | b) & 0xFFFFFF
        if msb:
            rem ^= CRC24_POLY
    return rem

def decode_callsign(bits56: list[int]) -> str:
    chars = []
    for i in range(8):
        val = 0
        for b in bits56[8 + i * 6 : 8 + (i + 1) * 6]:
            val = (val << 1) | b
        chars.append(CHARSET[val])
    return "".join(chars).strip()

def decode_altitude(bits12: list[int]) -> int | None:
    if bits12[7] == 1:
        n = 0
        for b in bits12[:7] + bits12[8:]:
            n = (n << 1) | b
        return n * 25 - 1000
    return None

def decode_velocity(bits56: list[int]) -> tuple[float | None, float | None]:
    st = (bits56[5] << 2) | (bits56[6] << 1) | bits56[7]
    if st in (1, 2):
        dew = bits56[13]
        vew = int("".join(map(str, bits56[14:24])), 2) - 1
        dns = bits56[24]
        vns = int("".join(map(str, bits56[25:35])), 2) - 1
        if vew < 0 or vns < 0:
            return None, None
        vx = -vew if dew else vew
        vy = -vns if dns else vns
        spd = math.hypot(vx, vy)
        hdg = (math.degrees(math.atan2(vx, vy)) + 360.0) % 360.0
        return round(spd, 1), round(hdg, 1)
    return None, None

def cpr_nl(lat: float) -> int:
    if abs(lat) >= 87.0:
        return 1
    nz = 15.0
    a = 1.0 - math.cos(math.pi / (2.0 * nz))
    b = math.cos(math.pi / 180.0 * abs(lat)) ** 2
    nl = 2.0 * math.pi / math.acos(1.0 - a / b)
    return int(math.floor(nl))

def decode_cpr_global(even_bits: list[int], odd_bits: list[int], recent_odd: bool) -> tuple[float | None, float | None]:
    lat_e = int("".join(map(str, even_bits[22:39])), 2) / 131072.0
    lon_e = int("".join(map(str, even_bits[39:56])), 2) / 131072.0
    lat_o = int("".join(map(str, odd_bits[22:39])), 2) / 131072.0
    lon_o = int("".join(map(str, odd_bits[39:56])), 2) / 131072.0

    dlat_e, dlat_o = 360.0 / 60.0, 360.0 / 59.0
    j = math.floor(59.0 * lat_e - 60.0 * lat_o + 0.5)
    rlat_e = dlat_e * ((j % 60) + lat_e)
    rlat_o = dlat_o * ((j % 59) + lat_o)
    if rlat_e >= 270.0:
        rlat_e -= 360.0
    if rlat_o >= 270.0:
        rlat_o -= 360.0
    if cpr_nl(rlat_e) != cpr_nl(rlat_o):
        return None, None

    rlat = rlat_o if recent_odd else rlat_e
    nl = cpr_nl(rlat)
    if recent_odd:
        ni = max(nl - 1, 1)
        dlon = 360.0 / ni
        m = math.floor(lon_e * (nl - 1) - lon_o * nl + 0.5)
        rlon = dlon * ((m % ni) + lon_o)
    else:
        ni = max(nl, 1)
        dlon = 360.0 / ni
        m = math.floor(lon_e * (nl - 1) - lon_o * nl + 0.5)
        rlon = dlon * ((m % ni) + lon_e)
    if rlon >= 180.0:
        rlon -= 360.0
    if not (-90.0 <= rlat <= 90.0 and -180.0 <= rlon <= 180.0):
        return None, None
    return round(rlat, 5), round(rlon, 5)

def main() -> int:
    parser = argparse.ArgumentParser(description="Export ADS-B CRC-24 decoded frames to CSV, JSON, and GeoJSON")
    parser.add_argument("input", type=Path)
    parser.add_argument("--fs", type=float, default=2400000.0)
    parser.add_argument("--outdir", type=Path, default=Path("adsb_export"))
    args = parser.parse_args()

    args.outdir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with args.input.open("rb") as f:
        x = np.fromfile(f, dtype=np.complex64)
    z = x.astype(np.complex128) - np.mean(x.astype(np.complex128))
    mag = np.abs(z)

    up = 5
    m_up = np.interp(np.arange(0.0, len(mag) - 1, 1.0 / up), np.arange(len(mag), dtype=np.float64), mag)
    tpl = np.repeat(np.array([1, -1, 1, -1, -1, -1, -1, 1, -1, 1, -1, -1, -1, -1, -1, -1], dtype=np.float64), 6)
    nfft = 1 << int(math.ceil(math.log2(len(m_up) + len(tpl))))
    corr = np.fft.irfft(np.fft.rfft(m_up, n=nfft) * np.conj(np.fft.rfft(tpl, n=nfft)), n=nfft)[: len(m_up) - 1500]
    cand = np.flatnonzero(corr > float(np.median(m_up)) * 16.0)

    frames = []
    aircraft = {}
    cpr_buf = {}
    last_pk = -1500

    for idx in cand:
        i = int(idx)
        if i - last_pk < 1350:
            continue
        pk = i + int(np.argmax(corr[i : min(len(corr), i + 6)]))
        ds = pk + 96
        if ds + 112 * 12 >= len(m_up):
            continue

        blk = m_up[ds : ds + 112 * 12].reshape(112, 12)
        e0 = np.sum(blk[:, :6], axis=1)
        e1 = np.sum(blk[:, 6:], axis=1)
        bits = (e0 > e1).astype(int).tolist()
        conf = np.abs(e0 - e1)

        df = int("".join(map(str, bits[:5])), 2)
        valid_len, corr_type = 0, "EXACT"
        if df in (17, 18):
            if crc24_rem(bits[:112]) == 0:
                valid_len = 112
            else:
                for b_idx in np.argsort(conf[:112])[:10]:
                    bits[b_idx] ^= 1
                    if crc24_rem(bits[:112]) == 0:
                        valid_len, corr_type = 112, "1BIT_CORRECTED"
                        break
                    bits[b_idx] ^= 1
        elif df == 11 and crc24_rem(bits[:56]) == 0:
            valid_len = 56

        if valid_len == 0:
            continue

        last_pk = pk
        t_sec = round(pk / (args.fs * up), 4)
        ub = bits[:valid_len]
        icao = f"{int(''.join(map(str, ub[8:32])), 2):06X}"
        hex_raw = "".join(f"{int(''.join(map(str, ub[k:k+4])), 2):X}" for k in range(0, valid_len, 4))

        ac = aircraft.setdefault(icao, {
            "icao": icao, "exact_frames": 0, "corrected_frames": 0,
            "callsign": None, "altitude_ft": None, "speed_kt": None, "heading_deg": None,
            "last_lat": None, "last_lon": None, "track": [], "first_seen_s": t_sec, "last_seen_s": t_sec
        })
        ac["last_seen_s"] = t_sec
        if corr_type == "EXACT":
            ac["exact_frames"] += 1
        else:
            ac["corrected_frames"] += 1

        frec = {"time_s": t_sec, "df": df, "icao": icao, "crc": corr_type, "hex": hex_raw}
        if df in (17, 18):
            tc = int("".join(map(str, ub[32:37])), 2)
            frec["tc"] = tc
            if 1 <= tc <= 4:
                cs = decode_callsign(ub[32:88])
                if cs:
                    ac["callsign"] = cs
                    frec["callsign"] = cs
            elif 9 <= tc <= 18:
                alt = decode_altitude(ub[40:52])
                if alt is not None:
                    ac["altitude_ft"] = alt
                    frec["altitude_ft"] = alt
                odd_flag = ub[53]
                cb = cpr_buf.setdefault(icao, {})
                cb[odd_flag] = (t_sec, ub[32:88])
                if 0 in cb and 1 in cb and abs(cb[0][0] - cb[1][0]) <= 15.0:
                    lat, lon = decode_cpr_global(cb[0][1], cb[1][1], recent_odd=(odd_flag == 1))
                    if lat is not None:
                        ac["last_lat"], ac["last_lon"] = lat, lon
                        frec["lat"], frec["lon"] = lat, lon
                        ac["track"].append({"time_s": t_sec, "lat": lat, "lon": lon, "alt_ft": ac["altitude_ft"]})
            elif tc == 19:
                spd, hdg = decode_velocity(ub[32:88])
                if spd is not None:
                    ac["speed_kt"], ac["heading_deg"] = spd, hdg
                    frec["speed_kt"], frec["heading_deg"] = spd, hdg
        frames.append(frec)

    # 1. Save JSON
    (args.outdir / "adsb_all_frames.json").write_text(json.dumps({"total_frames": len(frames), "unique_aircraft": len(aircraft), "aircraft": list(aircraft.values()), "frames": frames}, indent=2), encoding="utf-8")

    # 2. Save CSV Summary
    with (args.outdir / "adsb_aircraft_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["icao", "callsign", "exact_frames", "corrected_frames", "altitude_ft", "speed_kt", "heading_deg", "last_lat", "last_lon", "first_seen_s", "last_seen_s"])
        w.writeheader()
        for ac in sorted(aircraft.values(), key=lambda a: a["exact_frames"] + a["corrected_frames"], reverse=True):
            row = {k: ac[k] for k in w.fieldnames}
            w.writerow(row)

    # 3. Save GeoJSON Map File
    features = []
    for ac in aircraft.values():
        if len(ac["track"]) >= 2:
            features.append({
                "type": "Feature",
                "properties": {"icao": ac["icao"], "callsign": ac["callsign"], "altitude_ft": ac["altitude_ft"], "speed_kt": ac["speed_kt"]},
                "geometry": {"type": "LineString", "coordinates": [[pt["lon"], pt["lat"]] for pt in ac["track"]]}
            })
        if ac["last_lat"] is not None:
            features.append({
                "type": "Feature",
                "properties": {"icao": ac["icao"], "callsign": ac["callsign"], "altitude_ft": ac["altitude_ft"], "speed_kt": ac["speed_kt"], "heading_deg": ac["heading_deg"]},
                "geometry": {"type": "Point", "coordinates": [ac["last_lon"], ac["last_lat"]]}
            })
    (args.outdir / "adsb_flight_tracks.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": features}, indent=2), encoding="utf-8")

    print("=" * 80)
    print(f"EXPORT COMPLETE ({time.time()-t0:.1f}s) | Frames: {len(frames)} | Aircraft: {len(aircraft)}")
    print(f"  CSV     : {args.outdir / 'adsb_aircraft_summary.csv'}")
    print(f"  JSON    : {args.outdir / 'adsb_all_frames.json'}")
    print(f"  GeoJSON : {args.outdir / 'adsb_flight_tracks.geojson'}")
    print("=" * 80)
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
