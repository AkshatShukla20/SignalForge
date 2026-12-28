from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from serial_data import (
    WiFiSerialReader,
    channel_congestion,
    generate_mock_scan,
    list_serial_ports,
    recommend_channel,
    scan_laptop_wifi,
)
from visuals import (
    CSS,
    ap_color,
    channel_load_figure,
    rssi_history_figure,
    security_figure,
    signal_quality,
    spectrum_figure,
    status_pill,
)

HISTORY_WINDOW = timedelta(minutes=10)
SRC_MOCK = "Simulated data"
SRC_LAPTOP = "This laptop's Wi-Fi (Windows)"
SRC_SERIAL = "ESP scanner (USB serial)"
CHART_CONFIG = {"displayModeBar": False}

st.set_page_config(
    page_title="SignalForge — 2.4 GHz Spectrum Analyzer",
    page_icon="📡",
    layout="wide",
)
st.markdown(CSS, unsafe_allow_html=True)
st.markdown(
    '<p class="sf-title">SignalForge</p>'
    '<p class="sf-sub">2.4 GHz Wi-Fi spectrum and telemetry dashboard</p>',
    unsafe_allow_html=True,
)


@st.cache_resource
def get_reader() -> WiFiSerialReader:
    """One process-wide reader, so a browser refresh never orphans the open COM port."""
    return WiFiSerialReader()


reader = get_reader()

# --- Session State Initialization ---
if "latest_df" not in st.session_state:
    st.session_state.latest_df = pd.DataFrame()
if "scan_count" not in st.session_state:
    st.session_state.scan_count = 0
if "rssi_history" not in st.session_state:
    st.session_state.rssi_history = []
if "last_source" not in st.session_state:
    st.session_state.last_source = None
if "laptop_error" not in st.session_state:
    st.session_state.laptop_error = None


def clear_data() -> None:
    st.session_state.latest_df = pd.DataFrame()
    st.session_state.rssi_history = []
    st.session_state.scan_count = 0


# --- Sidebar Controls ---
with st.sidebar:
    st.header("Telemetry source")
    source = st.radio("Data source", [SRC_MOCK, SRC_LAPTOP, SRC_SERIAL], label_visibility="collapsed")
    use_mock = source == SRC_MOCK
    use_laptop = source == SRC_LAPTOP
    use_serial = source == SRC_SERIAL

    selected_port = st.selectbox("Hardware COM port", list_serial_ports(), disabled=not use_serial)
    baudrate = st.selectbox("Baud rate", [115200, 9600], index=0, disabled=not use_serial)
    refresh_sec = st.slider("Refresh interval (sec)", 1.0, 5.0, 2.0, 0.5)
    auto_stream = st.toggle("Live stream", value=True)
    use_3d = st.toggle("3D charts", value=True)
    refresh_now = st.button("Refresh now", disabled=auto_stream)

    if use_serial:
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Connect"):
                ok, msg = reader.connect(selected_port, baudrate)
                clear_data()
                if ok:
                    st.success(msg)
                else:
                    st.error(f"Port error: {msg}")
        with col2:
            if st.button("Disconnect"):
                reader.close()
                clear_data()
                st.info("Disconnected")

    st.markdown("---")
    if st.button("Clear RSSI history"):
        st.session_state.rssi_history = []

# Switching source: close the serial port and drop the previous source's data.
if st.session_state.last_source is not None and st.session_state.last_source != source:
    reader.close()
    clear_data()
st.session_state.last_source = source


# --- Data Acquisition ---
def record_history(df: pd.DataFrame) -> None:
    """Appends this scan to the rolling RSSI history (last 10 minutes)."""
    now = datetime.now()
    cutoff = now - HISTORY_WINDOW
    kept = [row for row in st.session_state.rssi_history if row["time"] >= cutoff]
    kept.extend(
        {"time": now, "bssid": bssid, "label": label, "rssi": rssi}
        for bssid, label, rssi in zip(df["bssid"], df["label"], df["rssi"])
    )
    st.session_state.rssi_history = kept


def acquire() -> None:
    if use_mock:
        df = generate_mock_scan()
    elif use_laptop:
        df, st.session_state.laptop_error = scan_laptop_wifi()
    else:
        df = reader.read_latest_scan()
    if df.empty:
        return
    st.session_state.latest_df = df
    st.session_state.scan_count += 1
    record_history(df)


# Manual refresh runs here (outside the fragment) so a widget click inside the
# fragment never triggers a second acquisition.
if refresh_now and not auto_stream:
    acquire()


def connection_pill() -> str:
    if use_mock:
        return status_pill("sf-live", "Simulated data")
    if use_laptop:
        if st.session_state.laptop_error:
            return status_pill("sf-off", "Laptop Wi-Fi scan failed")
        if st.session_state.scan_count:
            return status_pill("sf-live", "Live: this laptop's Wi-Fi scan")
        return status_pill("sf-warn", "Scanning with laptop Wi-Fi")
    if reader.is_open:
        if reader.diagnostics()["scans"]:
            return status_pill("sf-live", f"Live on {reader.port} at {reader.baudrate} baud")
        return status_pill("sf-warn", f"Connected to {reader.port}, waiting for data")
    return status_pill("sf-off", "Disconnected")


# --- Dashboard Visuals ---
def live_view() -> None:
    if auto_stream:
        acquire()

    df = st.session_state.latest_df
    st.markdown(connection_pill(), unsafe_allow_html=True)

    if use_laptop:
        if st.session_state.laptop_error:
            st.error(st.session_state.laptop_error)
        else:
            st.caption(
                "Showing 2.4 GHz networks heard by this laptop. 5 GHz networks are not "
                "included. Windows refreshes its scan list every so often, so values may "
                "update slowly."
            )

    if use_serial:
        diag = reader.diagnostics()
        if reader.error:
            st.error(reader.error)
        elif not reader.is_open:
            st.warning("Hardware mode is on. Pick your COM port in the sidebar and click Connect.")
        if diag["problem"]:
            st.warning(diag["problem"])

    if df.empty:
        if use_mock or use_laptop or reader.is_open:
            st.info("Waiting for the first scan. Turn on Live stream or press Refresh now.")
        if use_serial:
            with st.expander("Serial diagnostics"):
                st.json(reader.diagnostics())
        return

    cong = channel_congestion(df)
    rec = recommend_channel(cong)

    # 1. KPI strip
    with st.container(border=True):
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Networks in range", len(df))

        top = df.iloc[0]
        m2.metric("Strongest signal", f"{top['rssi']} dBm", top["ssid"], delta_color="off")

        busiest = cong.loc[cong["congestion"].idxmax()]
        m3.metric(
            "Most congested channel",
            f"Ch {int(busiest['channel'])}",
            f"{int(busiest['ap_count'])} APs on it",
            delta_color="off",
        )

        rec_row = cong[cong["channel"] == rec].iloc[0]
        m4.metric(
            "Suggested channel",
            f"Ch {rec}",
            f"load {rec_row['congestion']:.1f}, best of 1/6/11",
            delta_color="off",
        )

        m5.metric("Open networks", int((df["security"] == "OPEN").sum()))

    # 2. Spectrum (hero)
    with st.container(border=True):
        st.subheader("Spectrum")
        st.plotly_chart(spectrum_figure(df, rec), theme=None, config=CHART_CONFIG)
        st.caption(
            "Each curve is one access point. Height is signal strength and width is the "
            "22 MHz it occupies, so curves that overlap interfere with each other."
        )

    # 3. Channel load and security split
    left, right = st.columns([3, 2])
    with left, st.container(border=True):
        st.subheader("Channel load")
        st.plotly_chart(channel_load_figure(cong, rec, three_d=use_3d), theme=None, config=CHART_CONFIG)
        st.caption(
            "Each AP is weighted by signal strength and spread onto neighbouring "
            "channels. The highlighted bar is the suggested channel; numbers show AP counts."
        )
    with right, st.container(border=True):
        st.subheader("Security")
        sec_counts = df["security"].value_counts().reset_index()
        sec_counts.columns = ["security", "count"]
        st.plotly_chart(security_figure(sec_counts, three_d=use_3d), theme=None, config=CHART_CONFIG)

    # 4. RSSI tracker, per BSSID so mesh nodes and hidden APs stay separate
    with st.container(border=True):
        st.subheader("Signal over time")
        labels = dict(zip(df["bssid"], df["label"]))
        options = sorted(labels, key=lambda b: labels[b])
        selected_bssid = st.selectbox(
            "Access point to track",
            options,
            format_func=lambda b: labels.get(b, b),
            key="track_bssid",
        )
        hist_df = pd.DataFrame(st.session_state.rssi_history)
        target_hist = (
            hist_df[hist_df["bssid"] == selected_bssid] if not hist_df.empty else hist_df
        )
        if len(target_hist) > 1:
            st.plotly_chart(
                rssi_history_figure(target_hist, ap_color(selected_bssid)),
                theme=None,
                config=CHART_CONFIG,
            )
        else:
            st.caption("Collecting samples for this access point…")

    # 5. Access point table
    st.subheader("Access points")
    table = df.assign(
        strength=df["rssi"] + 100,
        quality=df["rssi"].map(signal_quality),
    )
    st.dataframe(
        table[
            ["ssid", "bssid", "channel", "security", "rssi", "strength", "quality", "estimated_distance_m"]
        ],
        hide_index=True,
        column_config={
            "ssid": "Network",
            "bssid": "BSSID",
            "channel": st.column_config.NumberColumn("Ch", format="%d"),
            "security": "Security",
            "rssi": st.column_config.NumberColumn("dBm", format="%d"),
            "strength": st.column_config.ProgressColumn(
                "Signal", min_value=0, max_value=70, format="%d dB"
            ),
            "quality": "Quality",
            "estimated_distance_m": st.column_config.NumberColumn("Est. distance (m)", format="%.1f"),
        },
    )

    if use_serial:
        with st.expander("Serial diagnostics"):
            st.json(reader.diagnostics())


live_fragment = st.fragment(run_every=refresh_sec if auto_stream else None)(live_view)
live_fragment()