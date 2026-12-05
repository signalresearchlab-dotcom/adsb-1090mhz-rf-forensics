#!/usr/bin/env python3
"""
Builds the final 3 ADS-B project deliverables:
1. Aircraft Registry & Airline Intelligence CSV (adsb_enriched_intelligence.csv)
2. Interactive Zoomable Leaflet Web Radar Map (adsb_interactive_radar.html)
3. Multi-Page Publication PDF Forensic Report (SRL_ADSB_Forensic_Report.pdf)
"""
from __future__ import annotations
import csv, json, html
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages


def icao_country_and_operator(icao_hex: str, callsign: str) -> tuple[str, str]:
    val = int(icao_hex, 16)
    if 0x400000 <= val <= 0x43FFFF:
        country = "United Kingdom"
    elif 0x4CA000 <= val <= 0x4CAFFF:
        country = "Ireland"
    elif 0x4A0000 <= val <= 0x4A7FFF:
        country = "Romania"
    elif 0x3C0000 <= val <= 0x3FFFFF:
        country = "Germany"
    elif 0x340000 <= val <= 0x37FFFF:
        country = "Spain"
    elif 0x490000 <= val <= 0x497FFF:
        country = "Portugal"
    elif 0x440000 <= val <= 0x447FFF:
        country = "Austria"
    elif 0x4D0000 <= val <= 0x4D03FF:
        country = "Luxembourg"
    elif 0x4D2000 <= val <= 0x4D27FF:
        country = "Malta"
    else:
        country = "Europe / ICAO Allocated"

    cs = (callsign or "").upper()
    if cs.startswith("RYR"):
        op = "Ryanair"
    elif cs.startswith("EIN"):
        op = "Aer Lingus"
    elif cs.startswith("ROT"):
        op = "TAROM"
    elif cs.startswith("BAW"):
        op = "British Airways"
    elif cs.startswith("EZY"):
        op = "easyJet"
    elif cs.startswith("DLH"):
        op = "Lufthansa"
    elif cs.startswith("MDAWN"):
        op = "Private / Executive (G-MDAW / MDAWN)"
    else:
        op = "Commercial / General Aviation"
    return country, op


def main() -> int:
    rep_dir = Path("/home/lts/Desktop/adsb/out_adsb/08_final_adsb_report")
    all_data = json.loads((rep_dir / "adsb_all_frames.json").read_text(encoding="utf-8"))

    rf_path = rep_dir / "adsb_rf_fingerprinting_forensics.csv"
    if rf_path.is_file():
        rf_rows = {r["icao"]: r for r in csv.DictReader(rf_path.open(encoding="utf-8"))}
    else:
        print(f"WARNING: {rf_path} not found — RF columns will be empty")
        rf_rows = {}

    enriched = []
    for ac in all_data["aircraft"]:
        icao = ac["icao"]
        cs = ac.get("callsign") or ""
        country, operator = icao_country_and_operator(icao, cs)
        rf = rf_rows.get(icao, {})
        enriched.append({
            "icao": icao,
            "callsign": cs,
            "registry_country": country,
            "operator": operator,
            "frames": ac["exact_frames"] + ac["corrected_frames"],
            "altitude_ft": ac.get("altitude_ft"),
            "vertical_rate_fpm": rf.get("vertical_rate_fpm", ""),
            "flight_phase": rf.get("flight_phase", ""),
            "speed_kt": ac.get("speed_kt"),
            "heading_deg": ac.get("heading_deg"),
            "last_lat": ac.get("last_lat"),
            "last_lon": ac.get("last_lon"),
            "slant_range_km": rf.get("slant_range_km", ""),
            "mean_snr_db": rf.get("mean_snr_db", ""),
            "transponder_cfo_khz": rf.get("transponder_cfo_khz", ""),
            "track": ac.get("track", []),
        })

    # ---------- 1. Enriched CSV ----------
    csv_out = rep_dir / "adsb_enriched_intelligence.csv"
    fieldnames = [k for k in enriched[0].keys() if k != "track"]
    with csv_out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in enriched:
            w.writerow({k: r[k] for k in fieldnames})

    # ---------- 2. Interactive Leaflet HTML ----------
    js_aircraft = json.dumps(enriched, indent=2)
    html_text = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>SRL ADS-B 1090 MHz Interactive Radar Map</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    body {{ margin: 0; background: #0b1320; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; }}
    #topbar {{ padding: 10px 18px; background: #111c2e; border-bottom: 1px solid #1e293b; display: flex; justify-content: space-between; align-items: center; }}
    #topbar h1 {{ margin: 0; font-size: 16px; color: #38bdf8; }}
    #topbar span {{ font-size: 13px; color: #94a3b8; }}
    #map {{ height: calc(100vh - 46px); width: 100%; }}
    .plane-label {{ background: rgba(15, 23, 42, 0.85); border: 1px solid #38bdf8; color: #f8fafc; font-size: 11px; font-weight: 600; padding: 1px 5px; border-radius: 4px; white-space: nowrap; }}
  </style>
</head>
<body>
  <div id="topbar">
    <h1>SRL ADS-B 1090 MHz Forensic Radar — London / Heathrow Airspace</h1>
    <span>Total CRC-24 Frames: {all_data['total_frames']} | Unique Aircraft: {len(enriched)} | Click any aircraft for telemetry</span>
  </div>
  <div id="map"></div>
  <script>
    const map = L.map('map').setView([51.47, -0.55], 8);
    L.tileLayer('https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
      attribution: '&copy; OpenStreetMap &copy; CARTO | Signal Research Lab (SRL)',
      subdomains: 'abcd',
      maxZoom: 19
    }}).addTo(map);

    const aircraft = {js_aircraft};
    const bounds = [];

    aircraft.forEach(ac => {{
      if (ac.track && ac.track.length >= 2) {{
        const coords = ac.track.map(p => [p.lat, p.lon]);
        L.polyline(coords, {{ color: '#38bdf8', weight: 2.5, opacity: 0.8 }}).addTo(map);
      }}
      if (ac.last_lat !== null && ac.last_lon !== null) {{
        bounds.push([ac.last_lat, ac.last_lon]);
        const hdg = ac.heading_deg || 0;
        const iconHtml = `<div style="transform: rotate(${{hdg}}deg); font-size: 20px; color: #facc15; text-shadow: 0 0 6px #000;">&#9992;</div>`;
        const icon = L.divIcon({{ html: iconHtml, className: '', iconSize: [22, 22], iconAnchor: [11, 11] }});
        const label = ac.callsign || ac.icao;
        const popup = `
          <div style="font-size:12.5px; line-height:1.5; color:#0f172a;">
            <strong style="font-size:14px;">${{label}}</strong> (ICAO: <code>${{ac.icao}}</code>)<br/>
            <b>Registry:</b> ${{ac.registry_country}} (${{ac.operator}})<br/>
            <b>Altitude:</b> ${{ac.altitude_ft ? ac.altitude_ft.toLocaleString() + ' ft' : 'N/A'}} (${{ac.flight_phase || 'N/A'}})<br/>
            <b>Vertical Rate:</b> ${{ac.vertical_rate_fpm ? ac.vertical_rate_fpm + ' ft/min' : 'N/A'}}<br/>
            <b>Speed / Heading:</b> ${{ac.speed_kt || 'N/A'}} kt @ ${{ac.heading_deg || 'N/A'}}&deg;<br/>
            <b>Slant Range:</b> ${{ac.slant_range_km || 'N/A'}} km<br/>
            <b>RF SNR / CFO:</b> ${{ac.mean_snr_db || 'N/A'}} dB | ${{ac.transponder_cfo_khz || 'N/A'}} kHz<br/>
            <b>CRC-24 Frames:</b> ${{ac.frames}}
          </div>`;
        L.marker([ac.last_lat, ac.last_lon], {{ icon }})
          .addTo(map)
          .bindPopup(popup)
          .bindTooltip(`${{label}} (${{ac.altitude_ft ? ac.altitude_ft + 'ft' : ''}})`, {{ permanent: true, direction: 'right', className: 'plane-label', offset: [10, 0] }});
      }}
    }});
    if (bounds.length > 0) map.fitBounds(bounds, {{ padding: [45, 45] }});
  </script>
</body>
</html>
"""
    html_out = rep_dir / "adsb_interactive_radar.html"
    html_out.write_text(html_text, encoding="utf-8")

    # ---------- 3. Multi-page PDF ----------
    pdf_out = rep_dir / "SRL_ADSB_Forensic_Report.pdf"
    with PdfPages(pdf_out) as pdf:
        # Page 1 — Executive summary + table
        fig = plt.figure(figsize=(11.69, 8.27), facecolor="white")
        fig.text(0.05, 0.93, "SIGNAL RESEARCH LAB (SRL) — ADS-B 1090 MHz FORENSIC CASE STUDY",
                 fontsize=15, fontweight="bold", color="#0f172a")
        fig.text(0.05, 0.895,
                 "End-to-End Physical-Layer RF Characterization, 2-PPM Demodulation & Mode-S Extended Squitter Telemetry",
                 fontsize=10, color="#475569")

        summary_txt = (
            f"• Capture Parameters : 1090.000 MHz Center Frequency | 2.400 MSPS Complex IQ | 102.09 Seconds\n"
            f"• Signal Conditioning: Carrier Frequency Offset corrected | 12 MHz Timing Grid | Matched Preamble Correlation\n"
            f"• Protocol Recovery  : {all_data['total_frames']} CRC-24 Verified Mode-S Frames | "
            f"{len(enriched)} Unique Aircraft | {sum(1 for a in enriched if a['last_lat'] is not None)} CPR Geolocated Tracks"
        )
        fig.text(0.05, 0.81, summary_txt, fontsize=9.5, family="monospace",
                 bbox=dict(boxstyle="round,pad=0.6", facecolor="#f1f5f9", edgecolor="#cbd5e1"))

        ax_tbl = fig.add_axes([0.05, 0.06, 0.90, 0.71])
        ax_tbl.axis("off")
        cols = ["ICAO", "Callsign", "Registry / Operator", "Frames", "Alt (ft)",
                "V/S (fpm)", "Spd (kt)", "Hdg", "SNR (dB)", "CFO (kHz)"]
        table_data = []
        for r in enriched[:22]:
            table_data.append([
                r["icao"],
                r["callsign"] or "—",
                f"{r['registry_country']} ({r['operator'][:14]})",
                str(r["frames"]),
                f"{r['altitude_ft']:,}" if r["altitude_ft"] else "—",
                str(r["vertical_rate_fpm"]) if r["vertical_rate_fpm"] != "" else "—",
                str(r["speed_kt"]) if r["speed_kt"] else "—",
                f"{r['heading_deg']}°" if r["heading_deg"] is not None else "—",
                str(r["mean_snr_db"]) if r["mean_snr_db"] != "" else "—",
                str(r["transponder_cfo_khz"]) if r["transponder_cfo_khz"] != "" else "—",
            ])
        tbl = ax_tbl.table(cellText=table_data, colLabels=cols, loc="center", cellLoc="center")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(8.2)
        tbl.scale(1.0, 1.32)
        for (row, col), cell in tbl.get_celld().items():
            if row == 0:
                cell.set_facecolor("#0f172a")
                cell.get_text().set_color("white")
                cell.get_text().set_weight("bold")
            elif row % 2 == 0:
                cell.set_facecolor("#f8fafc")
        pdf.savefig(fig)
        plt.close(fig)

        # Pages 2 & 3 — Embedded images
        for img_name in ["adsb_airspace_map.png", "adsb_rf_forensics_dashboard.png"]:
            img_p = rep_dir / img_name
            if img_p.is_file():
                fig2 = plt.figure(figsize=(11.69, 8.27), facecolor="#0b1320")
                ax2 = fig2.add_axes([0.02, 0.02, 0.96, 0.94])
                ax2.axis("off")
                ax2.imshow(plt.imread(str(img_p)))
                pdf.savefig(fig2)
                plt.close(fig2)
            else:
                print(f"WARNING: {img_p} not found — page skipped")

    print("=" * 80)
    print("ALL 3 FINAL DELIVERABLES GENERATED SUCCESSFULLY:")
    print(f"  1. Enriched Intelligence CSV : {csv_out}")
    print(f"  2. Interactive Web Radar Map : {html_out}")
    print(f"  3. Multi-Page PDF Report     : {pdf_out}")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
