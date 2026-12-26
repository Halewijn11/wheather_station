#here maybe past some links etc

import streamlit as st
import pandas as pd
import utils
import os

url = "https://docs.google.com/spreadsheets/d/1yW0NiWeuWjEp08eymjFQ62CqKhSegNa_FXcgl68Kf4Q/edit?gid=0#gid=0"
gs_url = "https://docs.google.com/spreadsheets/d/1yW0NiWeuWjEp08eymjFQ62CqKhSegNa_FXcgl68Kf4Q/edit?gid=0#gid=0"
st.write("The raw data of this project can be found back [in this google sheet](%s)." % gs_url)

github_url = "https://github.com/Halewijn11/wheather_station"
st.write("The source code for this project is available on [GitHub](%s)." % github_url)

st.subheader("Opstarten local")
st.code(
    'cd "C:\\Users\\u0045990\\Documents\\PlatformIO\\Projects\\wheather_station\\streamlit_app"\n'
    '& "C:\\Users\\u0045990\\AppData\\Local\\anaconda3\\Scripts\\streamlit.exe" run streamlit_app.py',
    language="powershell"
)

st.subheader("(Re)-sampling")
st.markdown("""
- Sample tijd is telkens 5 seconden, dus om 5 seconden meting van bv temp
- de min/max/avg worden dan berekend over alle 5 seconden in het archief interval (5 min).

Welke resolutie in grafiek wordt getoond hangt af van de span van de geselecteerde periode:
- Span ≤ 48u → raw data (geen resampling, elke meting apart)
- 48u < span ≤ 7d → resample naar 30min-interval
- 7d < span ≤ 30d → resample naar 1u-interval
- 30d < span ≤ 120d → resample naar 3u-interval
- 120d < span ≤ 3 jaar → resample naar 1 dag
- span > 3 jaar → resample naar 1 week
- Vanaf 1 dag per punt tonen de max-reeksen het hoogste (niet het gemiddelde) van de periode

Hoe een datapunt in een grafiek berekend wordt:
- De meeste kolommen (temperatuur, druk, licht, windsnelheid, ...) worden **gemiddeld** (mean) over alle metingen in het archiefinterval.
- `rain_mm` en `wind_pulses_total` worden **opgeteld** (sum) i.p.v. gemiddeld, want dat zijn hoeveelheden per interval, geen momentopnames.
- Alle grfaieken geven de gemiddelde waarde weer van het archive interval, dus gemiddelde over 5 min. ENkel bij de Temp kan je min en max laten tonen
- De cumulatieve regen wordt opnieuw gereset elke lokale (Europe/Brussels) middernacht.
- Helderheidsindex = gemeten energie tot nu / TOA-instraling tot nu (numeriek geïntegreerd sinds zonsopgang), als %
- TOA : Spencer (1971)-benaderingen voor declinatie/excentriciteit
- Heat Index (Grafieken-tab) : NWS-formule (Steadman 1979, Rothfusz-regressie 1990, herzien door NOAA in 1998), berekend uit sht_temperature_avg + sht_humidity_avg. Onder ~26.7°C wordt de eenvoudige middelingsformule gebruikt i.p.v. de volledige regressie (niet betekenisvol/geldig bij lagere temperaturen); erboven de volledige regressie met de officiële correctietermen voor lage (<13%) en hoge (>85%) vochtigheid. Berekening gebeurt intern in °F, weergave in °C.
- Dauwpunt wordt bereken met de formule van Magnus-Tetens.
""")

st.subheader("Herkomst van de data")
st.markdown("""
| periode | bron |
|---|---|
| 19 augustus 2011 - 29 december 2025 | Davis-station (WeatherLink) |
| **1 januari - 31 mei 2026** | **Ecowitt-station "ECO Affligem"** |
| vanaf juni 2026 | huidige LoRaWAN-sensor |

30 en 31 december 2025 ontbreken.

**Over de Ecowitt-data**
- Geëxporteerd van ecowitt.net op 26 december 2026, één meting per 30 minuten, omgezet met `tools/import_ecowitt.py`.
- Luchtdruk: **+3,9 hPa** bijgeteld (mediaan verschil met de Davis over januari-mei 2026).
- Regen: uit de maandteller van het station.
- Zonnestraling: enkel gemiddelde, geen maximum.
- Temperatuur en vocht niet gecorrigeerd. Ter vergelijking met de Davis: 's nachts ongeveer 3 °C kouder, 's middags ruim 1 °C warmer.
""")

st.subheader("Oude data (aug 2011 - mei 2026)")
st.markdown("""
| | op de PC | online |
|---|---|---|
| Detail (elke meting) | alle jaren | laatste 365 dagen |
| Ouder | idem | 1 waarde per dag |

- **Davis:** twee WeatherLink-exports, omgezet met `tools/build_history.py`. 2011-2013 om de 30 min, zonder min/max temperatuur en zonnestraling; zonnestraling enkel 2022-2025.
- **Niet gebruikt van de Davis:** wind na 27/12/2025 16:00 en regen na 28/12/2025 16:15 (sensoren gaven enkel nullen), alles van januari t/m mei 2026.
- **Geen kalibraties uit de sheet** op de oude data (die gelden vanaf juni 2026).
- **Windroos** vraagt detaildata en blijft online leeg voor oude maanden.

**Back-up van de sheet (enkel PC):** bij elke opstart (en om de 6 u) komen de nieuwe rijen in `sheet_backup.parquet`. Dat bestand en `history.parquet` staan in de map die in `streamlit_app/data/local_dir.txt` genoemd wordt (OneDrive).

**Jaarlijks opruimen (eerste keer vanaf juni 2027)**, in de projectmap:
""")
st.code(".venv\\Scripts\\python.exe tools\\archive_old_rows.py", language="powershell")
st.markdown("""
Het script controleert de back-up, bewaart de dagwaarden en zegt welke rijen je zelf uit de sheet mag verwijderen. Daarna `daily_history.parquet` committen en pushen.
""")

st.subheader("windroos")
st.markdown("""
data worden in windroos pas opgenomen vanaf wind_max 3 km/h en dit voor beide rozen
""")

st.subheader("Kalibraties")
st.caption(
    "Log van sensorkalibraties, handmatig bijgehouden in het 'Kalibraties'-tabblad "
    "van de Google Sheet (Datum, Kolom, Offset of Factor, Notitie), aangevuld met "
    "kalibraties die in de code zijn vastgelegd (zie hieronder). Per kolom wordt "
    "ofwel Offset (optelling) ofwel Factor (vermenigvuldiging) gebruikt, nooit beide."
)
st.markdown("""
**Barometer (luchtdruk)**
- Correctie: **+4,5 hPa** totaal op de gemeten luchtdruk (`bmp_pressure_avg`), geldig **vanaf 5 december 2026**.
- Opbouw: de bestaande kalibratie van **+4,1 hPa** (sheet, geldig vanaf 2 juni 2026) + een extra **+0,4 hPa** vanaf 5 december 2026. Data van vóór 5 december blijven dus op +4,1 hPa.
- De sensor meet in Pa, de offset staat in hPa en wordt intern ×100 omgerekend. De correctie wordt toegepast vóór alle grafieken en berekeningen (`apply_calibration_offsets` in `utils.py`).
- Een nieuwe kalibratie van een kolom **vervangt** de vorige (ze telt er niet bij). Een nieuwe rij in de sheet moet dus het nieuwe **totaal** bevatten, bv. 4,6 voor nog eens +0,1 hPa.
- Deze correctie staat in de code (`BUILTIN_CALIBRATIONS` in `utils.py`) omdat de app niet naar de sheet kan schrijven, en staat daarom ook in de tabel hieronder. Een sheet-rij met dezelfde datum heeft voorrang.
- `bmp_pressure_min` en `bmp_pressure_max` hebben (nog) geen correctie.
""")
calibration_log = utils.get_calibration_log()
if calibration_log.empty:
    st.caption("Nog geen kalibraties gelogd.")
else:
    st.dataframe(calibration_log, use_container_width=True, hide_index=True)

# st.markdown("check out this [link](%s)" % url)
# st.markdown("check out this [link](%s)" % url)
# """
# [**Vega-Lite examples.**](https://vega.github.io/vega-lite/examples/)
# """

