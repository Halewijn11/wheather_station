import streamlit as st
import pandas as pd
import altair as alt
import utils
import history
import os
import pytz
import calendar
from datetime import date, datetime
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
all_days = pd.concat([p for p in parts if not p.empty], ignore_index=True)
all_days = all_days[all_days['received_at'].dt.tz_convert(tz).dt.year == year]
days = all_days[all_days['sht_temperature_avg'].notna()]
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

# #--------------------- overzichtstabel -----------------------------
st.subheader(f"Overzicht {year}")
# One row per day, so every day counts once in the average
utils.render_overview_table(all_days, date(year, 1, 1), date(year, 12, 31), all_days['rain_mm'].sum())

# #--------------------- temperatuur per dag -----------------------------
st.subheader("Temperatuur per dag")

columns = {
    'Gemiddelde': 'sht_temperature_avg',
    'Max': 'sht_temperature_avg_daymax',
    'Min': 'sht_temperature_avg_daymin',
}
checks = st.columns([1, 1, 1, 3])
shown = []
for column, name in zip(checks, columns):
    with column:
        if st.checkbox(name, value=True, key=f"jaaroverzicht_dag_{name}"):
            shown.append(name)

if not shown:
    st.info("Vink minstens één reeks aan.")
else:
    # Every calendar day between first and last: a missing day stays a gap in the line.
    # Noon without time zone, so the browser never shifts it to another day.
    daily = days.set_index(days['received_at'].dt.tz_convert(tz).dt.tz_localize(None).dt.normalize())
    daily = daily[list(columns.values())].set_axis(list(columns), axis=1)
    daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max(), freq='D'))
    daily.index += pd.Timedelta(hours=12)
    daily = daily.rename_axis('dag').reset_index()
    # Line piece number: goes up at each missing day, so no line across a gap
    missing = daily[list(columns)].isna().all(axis=1)
    daily = daily.assign(stuk=missing.cumsum())[~missing]

    daily_melted = daily.melt(id_vars=['dag', 'stuk'], value_vars=shown, var_name='Variable', value_name='Value')

    month_names = '[' + ','.join(f"'{m}'" for m in MONTHS) + ']'
    day_x = alt.X(
        'dag:T', title=None,
        scale=alt.Scale(domain=[alt.DateTime(year=year, month=1, date=1),
                                alt.DateTime(year=year, month=12, date=31, hours=23)]),
        axis=alt.Axis(tickCount='month', labelExpr=f"{month_names}[month(datum.value)]"),
    )

    day_colors = {'Max': '#16A34A', 'Gemiddelde': '#2563EB', 'Min': '#DC2626'}
    day_base = alt.Chart(daily_melted).encode(
        x=day_x,
        y=alt.Y('Value:Q', title='°C'),
        color=alt.Color('Variable:N', title=None, legend=alt.Legend(orient='bottom'),
                        scale=alt.Scale(domain=shown, range=[day_colors[name] for name in shown])),
    )

    near_day = alt.selection_point(on='mouseover', nearest=True, fields=['dag'],
                                   encodings=['x'], empty=False)

    day_selectors = alt.Chart(daily).mark_rule().encode(
        x=day_x,
        opacity=alt.value(0),
        tooltip=[alt.Tooltip('dag:T', title='Datum', format='%d/%m/%Y')]
                + [alt.Tooltip(f'{name}:Q', format='.1f') for name in shown],
    ).add_params(near_day)

    day_rules = alt.Chart(daily_melted).mark_rule(color='#A1A6B4', strokeDash=[4, 4]).encode(
        x=day_x,
    ).transform_filter(near_day)

    day_points = day_base.mark_point(size=40, filled=True).encode(
        opacity=alt.condition(near_day, alt.value(1), alt.value(0))
    )

    day_chart = alt.layer(
        day_base.mark_line(strokeWidth=1.5).encode(detail='stuk:N'), day_selectors, day_rules, day_points
    ).properties(width='container', height=350)
    st.altair_chart(day_chart, use_container_width=True)
    st.caption("Per dag: het gemiddelde, de hoogste en de laagste meting.")

# #--------------------- regen ------------------------------------------
rain = all_days[all_days['rain_mm'].notna()]
rain_date = rain['received_at'].dt.tz_convert(tz).dt.tz_localize(None).dt.normalize()

st.subheader("Regenval per maand")
if rain.empty:
    st.info("Geen regendata voor dit jaar.")
else:
    # Same totals as the table on the Regen tab
    rain_grouped = rain.groupby(rain_date.dt.month)['rain_mm']
    rain_months = pd.DataFrame({'mm': rain_grouped.sum(), 'days': rain_grouped.size()})
    rain_months['month'] = [MONTHS[m - 1] for m in rain_months.index]
    rain_months['coverage'] = [f"{n} van {calendar.monthrange(year, m)[1]}" for m, n in rain_months['days'].items()]
    rain_months['status'] = ['Lopende maand' if (year, m) == (now_local.year, now_local.month) else 'Volledige maand'
                             for m in rain_months.index]

    month_base = alt.Chart(rain_months).encode(
        x=alt.X('month:O', title=None, sort=MONTHS, scale=alt.Scale(domain=MONTHS),
                axis=alt.Axis(labelAngle=0)),
        y=alt.Y('mm:Q', title='mm'),
        tooltip=[
            alt.Tooltip('month:N', title='Maand'),
            alt.Tooltip('mm:Q', title='mm', format='.1f'),
            alt.Tooltip('coverage:N', title='Dagen met data'),
        ],
    )
    month_bars = month_base.mark_bar(cornerRadiusEnd=4).encode(
        color=alt.Color('status:N', title=None, legend=None,
                        scale=alt.Scale(domain=['Volledige maand', 'Lopende maand'], range=['#2563EB', '#93C5FD']))
    )
    month_labels = month_base.mark_text(dy=-7, color='#57534E').encode(text=alt.Text('mm:Q', format='.0f'))
    st.altair_chart((month_bars + month_labels).properties(width='container', height=300),
                    use_container_width=True)
    note = f"Totaal {year}: {rain_months['mm'].sum():.1f} mm."
    if 'Lopende maand' in set(rain_months['status']):
        note += " De lichtblauwe maand loopt nog."
    st.caption(note)

    st.subheader("Regenval per dag")
    rain_days = pd.DataFrame({'dag': rain_date + pd.Timedelta(hours=12), 'mm': rain['rain_mm']})
    month_names = '[' + ','.join(f"'{m}'" for m in MONTHS) + ']'
    rain_x = alt.X(
        'dag:T', title=None,
        scale=alt.Scale(domain=[alt.DateTime(year=year, month=1, date=1),
                                alt.DateTime(year=year, month=12, date=31, hours=23)], padding=0, nice=False),
        axis=alt.Axis(tickCount='month', labelExpr=f"{month_names}[month(datum.value)]"),
    )
    rain_base = alt.Chart(rain_days).encode(x=rain_x)

    # Bars are 2 px wide: hover picks the nearest day instead of the bar itself
    near_rain = alt.selection_point(on='mouseover', nearest=True, fields=['dag'],
                                    encodings=['x'], empty=False)
    rain_selectors = rain_base.mark_rule().encode(
        opacity=alt.value(0),
        tooltip=[alt.Tooltip('dag:T', title='Datum', format='%d/%m/%Y'),
                 alt.Tooltip('mm:Q', title='mm', format='.1f')],
    ).add_params(near_rain)
    rain_rule = rain_base.mark_rule(color='#A1A6B4', strokeDash=[4, 4]).transform_filter(near_rain)
    rain_bars = rain_base.mark_bar(size=2, color='#2563EB').encode(y=alt.Y('mm:Q', title='mm'))

    st.altair_chart(alt.layer(rain_bars, rain_selectors, rain_rule).properties(width='container', height=300),
                    use_container_width=True)

# #--------------------- zon --------------------------------------------
# Irradiation per day = mean light intensity x measured minutes, as on the Zon tab
light = all_days[all_days['light_intensity_avg'].notna()]
light_date = light['received_at'].dt.tz_convert(tz).dt.tz_localize(None).dt.normalize()

st.subheader("Zonneschijn per maand")
if light.empty:
    st.info("Geen lichtmetingen voor dit jaar.")
    st.stop()

sun_kwh = light['light_intensity_avg'] * light['interval_min'].fillna(5) / 60 / 1000

sun_grouped = sun_kwh.groupby(light_date.dt.month)
sun_months = pd.DataFrame({'kwh': sun_grouped.sum(), 'days': sun_grouped.size()})
sun_months['month'] = [MONTHS[m - 1] for m in sun_months.index]
sun_months['coverage'] = [f"{n} van {calendar.monthrange(year, m)[1]}" for m, n in sun_months['days'].items()]
sun_months['status'] = ['Lopende maand' if (year, m) == (now_local.year, now_local.month) else 'Volledige maand'
                        for m in sun_months.index]

sun_base = alt.Chart(sun_months).encode(
    x=alt.X('month:O', title=None, sort=MONTHS, scale=alt.Scale(domain=MONTHS),
            axis=alt.Axis(labelAngle=0)),
    y=alt.Y('kwh:Q', title='kWh/m²'),
    tooltip=[
        alt.Tooltip('month:N', title='Maand'),
        alt.Tooltip('kwh:Q', title='kWh/m²', format='.1f'),
        alt.Tooltip('coverage:N', title='Dagen met data'),
    ],
)
sun_bars = sun_base.mark_bar(cornerRadiusEnd=4).encode(
    color=alt.Color('status:N', title=None, legend=None,
                    scale=alt.Scale(domain=['Volledige maand', 'Lopende maand'], range=['#F59E0B', '#FDE68A']))
)
sun_labels = sun_base.mark_text(dy=-7, color='#57534E').encode(text=alt.Text('kwh:Q', format='.0f'))
st.altair_chart((sun_bars + sun_labels).properties(width='container', height=300),
                use_container_width=True)
note = f"Zonne-instraling {year}: {sun_months['kwh'].sum():.0f} kWh/m²."
if 'Lopende maand' in set(sun_months['status']):
    note += " De lichtgele maand loopt nog."
st.caption(note + " Schatting op basis van de lichtsensor.")
# A low bar can just be a month with days missing
sun_incomplete = [f"{MONTHS[m - 1]} ({n} d)" for m, n in sun_months['days'].items()
                  if n < calendar.monthrange(year, m)[1]]
if sun_incomplete:
    st.caption("Onvolledige maanden: " + ", ".join(sun_incomplete) + ".")

st.subheader("Zonneschijn per dag")
light_days = pd.DataFrame({'dag': light_date + pd.Timedelta(hours=12), 'kwh': sun_kwh})
month_names = '[' + ','.join(f"'{m}'" for m in MONTHS) + ']'
light_x = alt.X(
    'dag:T', title=None,
    scale=alt.Scale(domain=[alt.DateTime(year=year, month=1, date=1),
                            alt.DateTime(year=year, month=12, date=31, hours=23)], padding=0, nice=False),
    axis=alt.Axis(tickCount='month', labelExpr=f"{month_names}[month(datum.value)]"),
)
light_base = alt.Chart(light_days).encode(x=light_x)

near_light = alt.selection_point(on='mouseover', nearest=True, fields=['dag'],
                                 encodings=['x'], empty=False)
light_selectors = light_base.mark_rule().encode(
    opacity=alt.value(0),
    tooltip=[alt.Tooltip('dag:T', title='Datum', format='%d/%m/%Y'),
             alt.Tooltip('kwh:Q', title='kWh/m²', format='.2f')],
).add_params(near_light)
light_rule = light_base.mark_rule(color='#A1A6B4', strokeDash=[4, 4]).transform_filter(near_light)
light_bars = light_base.mark_bar(size=2, color='#F59E0B').encode(y=alt.Y('kwh:Q', title='kWh/m²'))

st.altair_chart(alt.layer(light_bars, light_selectors, light_rule).properties(width='container', height=300),
                use_container_width=True)
