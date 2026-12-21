# ADS-B 1090 MHz Physical-Layer RF Forensics & Telemetry Decoder

An end-to-end Software-Defined Radio (SDR) digital signal processing and protocol reverse-engineering pipeline built in **Python & NumPy**. This project processes raw complex IQ baseband captures (`2.4 MSPS` @ `1090 MHz`) from physical-layer burst detection down to CRC-24 verified Mode-S Extended Squitter frames, global/local CPR geolocation, and transponder hardware oscillator fingerprinting.

## Key Technical Achievements
* **Signal Conditioning & Timing:** Removed `+14.48 kHz` Carrier Frequency Offset (CFO), interpolated IQ envelope to a `12 MHz` (`5x`) timing grid, and implemented matched-filter correlation for the `8.0 µs` Mode-S preamble.
* **Low-RAM Chunked Processing:** Engineered a streaming chunked architecture (`< 250 MB` RAM footprint) capable of processing multi-gigabyte raw `.cf32` captures (`245M+` samples).
* **Protocol & Error Correction:** Decoded **404 CRC-24 verified frames** (`DF-11` & `DF-17`) across **31 unique aircraft** using polynomial `0xFFF409` with confidence-guided 1-bit error recovery.
* **CPR Geolocation:** Combined double-packet (`Even + Odd`) **Global CPR** and single-packet receiver-anchored **Local CPR** to geolocate **19 aircraft** over London/Heathrow airspace.
* **RF Fingerprinting:** Extracted per-aircraft RSSI (`dBFS`), SNR (`dB`), slant range (`km`), vertical climb/descent rate (`ft/min`), and transponder crystal oscillator frequency offset (`CFO in kHz`).

## Visual Outputs
### Decoded Airspace Radar Map
![Airspace Radar Map](reports/adsb_airspace_map.png)

### Physical-Layer RF Fingerprinting & Telemetry Dashboard
![RF Forensics Dashboard](reports/adsb_rf_forensics_dashboard.png)

## Repository Structure
* `scripts/` — Modular Python decoders for chunked Mode-S extraction, Local CPR, RF fingerprinting, and report generation.
* `reports/` — Enriched aircraft intelligence CSV, GIS GeoJSON flight tracks, standalone Leaflet interactive web radar (`adsb_interactive_radar.html`), and multi-page PDF case study (`SRL_ADSB_Forensic_Report.pdf`).

---

## Author & License

- **Author:** Shahnawaz Khurram — Principal RF & DSP Engineer
- **Organization:** [Signal Research Lab](https://github.com/signalresearchlab-dotcom)
- **License:** MIT License (`Copyright (c) 2026 Shahnawaz Khurram — Signal Research Lab`)

## Consulting, Custom R&D & Collaboration

![Signal Research Lab — Consulting & Collaboration](https://raw.githubusercontent.com/signalresearchlab-dotcom/adsb-1090mhz-rf-forensics/main/SIGNAL_RESEARCH_LAB_SERVICES.png)
