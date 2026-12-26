import streamlit as st
import pandas as pd
import altair as alt
import utils
import history
import os
import pytz
import calendar
from datetime import datetime
from streamlit_autorefresh import st_autorefresh

MONTHS = ['jan', 'feb', 'mrt', 'apr', 'mei', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec']

st.set_page_config(layout="wide")
st.title("Jaaroverzicht")

st_autorefresh(interval=360_000, key="jaaroverzicht_autorefresh")

current_dir = os.path.dirname(__file__)
discharge_curve = pd.read_csv(os.path.join(current_dir, "..", "assets", 'LiPo_smooth_discharge_curve.csv'))
df = utils.get_data(discharge_curve)
utils.show_last_datapoint_caption(df)

tz = pytz.timezone('Europe/Brussels')
now_local = datetime.now(tz)

years = utils.available_years(df, 'sht_temperature_avg')
if not years:
    st.info("Geen temperatuurdata beschikbaar.")
    st.stop()

year_col, _ = st.columns([1, 2])
with year_col:
    year = st.selectbox(
        "Jaar", years,
        index=years.index(now_local.year) if now_local.year in years else len(years) - 1,
        key="jaaroverzicht_year",
    )

# One row per day: old days from the daily archive, live days summarised here
parts = [utils.daily_history_before(df)]
if not df.empty:
    parts.append(history.daily_summary(df))
days = pd.concat([p for p in parts if not p.empty], ignore_index=True)
local = days['received_at'].dt.tz_convert(tz)
days = days[(local.dt.year == year) & days['sht_temperature_avg'].notna()]
month_of_day = days['received_at'].dt.tz_convert(tz).dt.month

# #--------------------- temperatuur per maand -----------------------------
st.subheader("Temperatuur per maand")

if days.empty:
    st.warning("Geen data voor dit jaar")
    st.stop()

grouped = days.groupby(month_of_day)
monthly = pd.DataFrame({
    'Max': grouped['sht_temperature_avg_daymax'].max(),
    'Gemiddelde': grouped['sht_temperature_avg'].mean(),  # every day counts once
    'Min': grouped['sht_temperature_avg_daymin'].min(),
    'days': grouped.size(),
})
monthly['month'] = [MONTHS[m - 1] for m in monthly.index]
monthly['coverage'] = [f"{n} van {calendar.monthrange(year, m)[1]}" for m, n in monthly['days'].items()]

series = ['Max', 'Gemiddelde', 'Min']
melted = monthly.melt(id_vars=['month'], value_vars=series, var_name='Variable', value_name='Value')

# Same colors and hover as the daily temperature chart on Maandoverzicht
base = alt.Chart(melted).encode(
    x=alt.X('month:O', title=None, sort=MONTHS, scale=alt.Scale(domain=MONTHS),
            axis=alt.Axis(labelAngle=0)),
    y=alt.Y('Value:Q', title='°C'),
    color=alt.Color('Variable:N', title=None, legend=alt.Legend(orient='bottom'),
                    scale=alt.Scale(domain=series, range=['#16A34A', '#2563EB', '#DC2626'])),
)

nearest = alt.selection_point(on='mouseover', nearest=True, fields=['month'],
                              encodings=['x'], empty=False)

selectors = alt.Chart(monthly).mark_rule().encode(
    x=alt.X('month:O', sort=MONTHS),
    opacity=alt.value(0),
    tooltip=[
        alt.Tooltip('month:N', title='Maand'),
        alt.Tooltip('Max:Q', format='.1f'),
        alt.Tooltip('Gemiddelde:Q', format='.1f'),
        alt.Tooltip('Min:Q', format='.1f'),
        alt.Tooltip('coverage:N', title='Dagen met data'),
    ],
).add_params(nearest)

rules = alt.Chart(melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(
    x=alt.X('month:O', sort=MONTHS),
).transform_filter(nearest)

points = base.mark_point(size=60, filled=True).encode(
    opacity=alt.condition(nearest, alt.value(1), alt.value(0))
)

chart = alt.layer(base.mark_line(strokeWidth=2, point=True), selectors, rules, points).properties(
    width='container', height=350
)
st.altair_chart(chart, use_container_width=True)

st.caption(
    "Gemiddelde = gemiddelde van de daggemiddelden. Max en Min = hoogste en laagste meting "
    "van de maand (elke meting is zelf al een gemiddelde over het meetinterval)."
)
incomplete = [f"{MONTHS[m - 1]} ({n} d)" for m, n in monthly['days'].items()
              if n < calendar.monthrange(year, m)[1]]
if incomplete:
    st.caption("Onvolledige maanden: " + ", ".join(incomplete) + ".")

with st.expander("Cijfers"):
    table = monthly.set_index('month')[series].T
    table.columns.name = None
    st.dataframe(table.style.format('{:.1f}'), use_container_width=True)
