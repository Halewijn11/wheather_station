import streamlit as st
import importlib
import utils
importlib.reload(utils)
import pandas as pd

st.set_page_config(page_title="Weather Station")

# --- PAGE SETUP ---
dashboard_page = st.Page(
    "pages/dashboard.py",
    title="Grafieken",
    icon=":material/bar_chart:",
)
overlay_page = st.Page(
    "pages/overlay.py",
    title="Overlay",
    icon=":material/layers:",
)
today_page = st.Page(
    "pages/today.py",
    title="Today",
    icon=":material/today:",
    default=True,
)
regen_page = st.Page(
    "pages/regen.py",
    title="Regen",
    icon=":material/rainy:",
)
zon_page = st.Page(
    "pages/zon.py",
    title="Zon",
    icon=":material/wb_sunny:",
)
maandoverzicht_page = st.Page(
    "pages/maandoverzicht.py",
    title="Maandoverzicht",
    icon=":material/calendar_month:",
)
jaaroverzicht_page = st.Page(
    "pages/jaaroverzicht.py",
    title="Jaaroverzicht",
    icon=":material/date_range:",
)
status_page = st.Page(
    "pages/status.py",
    title="Status",
    icon=":material/memory:",
)

info_page = st.Page(
    "pages/info.py",
    title="info",
    icon=":material/info:",
)


# project_2_page = st.Page(
#     "views/chatbot.py",
#     title="Chat Bot",
#     # icon=":material/smart_toy:",
# )

# --- NAVIGATION SETUP [WITHOUT SECTIONS] ---
pg = st.navigation(pages=[today_page, dashboard_page, regen_page, zon_page, maandoverzicht_page, jaaroverzicht_page, overlay_page, status_page, info_page])

# --- RUN NAVIGATION ---
pg.run()