"""SignalForge look and feel: palette, CSS, and Plotly figure builders (2D and 3D)."""

from __future__ import annotations

import html
import math
import zlib

import numpy as np
import pandas as pd
import plotly.graph_objects as go

# --- Palette -----------------------------------------------------------------
BG = "#0F1722"
PANEL = "#162231"
GRID = "#26364A"
TEXT = "#E6EDF5"
MUTED = "#8FA3B8"
MINT = "#5EE6A8"
AMBER = "#FFC857"
ROSE = "#FF7AA2"
CYAN = "#4CC9F0"
VIOLET = "#A78BFA"
SLATE = "#64748B"

# Stable per-AP colours (hashed from BSSID so a curve keeps its colour between scans).
AP_COLORS = [CYAN, "#9B8CFF", AMBER, MINT, ROSE, "#6FA8FF", "#FF9F5A", "#C6E86B"]

FONT = "IBM Plex Sans, system-ui, sans-serif"
FLOOR = -100  # dBm treated as "no signal" for curve height
CEIL = -30
SIGMA_MHZ = 4.8  # Gaussian approximation of a 22 MHz 802.11 channel mask
SPECTRUM_X = np.linspace(2399, 2485, 400)

# Channel-load colour thresholds, on an absolute scale (not relative to the busiest channel).
LOAD_MID = 1.0
LOAD_HIGH = 2.0
LOAD_SCALE_MAX = 3.0

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Sora:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');

html, body, .stApp { font-family: 'IBM Plex Sans', system-ui, sans-serif; }
.block-container { padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1400px; }
footer, #MainMenu { visibility: hidden; }

.sf-title {
  font-family: 'Sora', system-ui, sans-serif; font-size: 2.1rem; font-weight: 700;
  letter-spacing: -0.02em; line-height: 1.1; margin: 0;
}
.sf-sub { color: #8FA3B8; margin: .3rem 0 1rem 0; font-size: 1rem; }

.sf-status {
  display: inline-flex; align-items: center; gap: .55rem; padding: .35rem .85rem;
  border: 1px solid #26364A; border-radius: 999px; background: #162231;
  font-size: .9rem; color: #E6EDF5; margin-bottom: .9rem;
}
.sf-dot { width: .6rem; height: .6rem; border-radius: 50%; background: #8FA3B8; }
.sf-live .sf-dot { background: #5EE6A8; animation: sf-pulse 2.2s ease-out infinite; }
.sf-warn .sf-dot { background: #FFC857; }
.sf-off  .sf-dot { background: #FF7AA2; }
@keyframes sf-pulse {
  0%   { box-shadow: 0 0 0 0 rgba(94, 230, 168, .55); }
  70%  { box-shadow: 0 0 0 .55rem rgba(94, 230, 168, 0); }
  100% { box-shadow: 0 0 0 0 rgba(94, 230, 168, 0); }
}
@media (prefers-reduced-motion: reduce) { .sf-live .sf-dot { animation: none; } }

h2, h3 { font-family: 'Sora', system-ui, sans-serif; letter-spacing: -0.01em; }
[data-testid="stMetricLabel"] p { color: #8FA3B8; font-size: .92rem; }
[data-testid="stMetricValue"] {
  font-family: 'Sora', system-ui, sans-serif; font-weight: 600; font-size: 1.9rem;
  font-variant-numeric: tabular-nums;
}
[data-testid="stMetricDelta"] { font-size: .85rem; }
[data-testid="stVerticalBlockBorderWrapper"] { border-color: #26364A; border-radius: 14px; }
[data-testid="stSidebar"] { border-right: 1px solid #26364A; }
</style>
"""


# --- Helpers -----------------------------------------------------------------
def channel_freq(ch: int) -> int:
    """Centre frequency in MHz for a 2.4 GHz Wi-Fi channel."""
    return 2484 if ch == 14 else 2407 + 5 * ch


def hex_to_rgba(color: str, alpha: float) -> str:
    color = color.lstrip("#")
    r, g, b = (int(color[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def ap_color(bssid: str) -> str:
    return AP_COLORS[zlib.crc32(str(bssid).encode()) % len(AP_COLORS)]


def display_name(ssid: str, bssid: str) -> str:
    return f"hidden ({str(bssid)[-5:]})" if ssid == "<HIDDEN>" else ssid


def signal_quality(rssi: int) -> str:
    if rssi >= -55:
        return "Excellent"
    if rssi >= -67:
        return "Good"
    if rssi >= -77:
        return "Fair"
    if rssi >= -87:
        return "Weak"
    return "Dead"


def status_pill(css_class: str, text: str) -> str:
    return (
        f'<span class="sf-status {css_class}"><span class="sf-dot"></span>'
        f"{html.escape(text)}</span>"
    )


def _style(fig: go.Figure, height: int) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT, size=13),
        margin=dict(l=8, r=8, t=30, b=8),
        hoverlabel=dict(bgcolor=PANEL, bordercolor=GRID, font=dict(color=TEXT)),
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID, zerolinecolor=GRID, automargin=True)
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, zerolinecolor=GRID, automargin=True)
    return fig


# --- Spectrum ----------------------------------------------------------------
def spectrum_figure(df: pd.DataFrame, suggested: int) -> go.Figure:
    """Spectrum view: one filled Gaussian curve per AP, centred on its channel frequency.

    Curve height is plotted as (rssi - floor) so the fill sits under the curve; the
    y-axis tick labels are relabelled back to dBm.
    """
    fig = go.Figure()

    sf = channel_freq(suggested)
    fig.add_vrect(
        x0=sf - 11, x1=sf + 11, fillcolor=MINT, opacity=0.07, line_width=0, layer="below"
    )
    fig.add_annotation(
        x=sf, y=1.0, yref="paper", yanchor="bottom", showarrow=False,
        text=f"suggested: channel {suggested}", font=dict(size=12, color=MINT),
    )

    # Weak APs first so strong ones sit on top.
    for row in df.sort_values("rssi").itertuples():
        fc = channel_freq(row.channel)
        height = row.rssi - FLOOR
        y = height * np.exp(-0.5 * ((SPECTRUM_X - fc) / SIGMA_MHZ) ** 2)
        color = ap_color(row.bssid)
        name = html.escape(display_name(row.ssid, row.bssid))
        fig.add_trace(
            go.Scatter(
                x=SPECTRUM_X,
                y=y,
                mode="lines",
                fill="tozeroy",
                line=dict(color=color, width=2),
                fillcolor=hex_to_rgba(color, 0.22),
                hovertemplate=(
                    f"<b>{name}</b><br>{row.rssi} dBm, channel {row.channel}"
                    f" ({fc} MHz)<br>{html.escape(str(row.security))}<extra></extra>"
                ),
                showlegend=False,
            )
        )

    # Label the six strongest curves at their peaks.
    for row in df.head(6).itertuples():
        name = display_name(row.ssid, row.bssid)
        if len(name) > 20:
            name = name[:19] + "…"
        fig.add_annotation(
            x=channel_freq(row.channel),
            y=row.rssi - FLOOR,
            text=html.escape(name),
            showarrow=False,
            yshift=11,
            font=dict(size=11, color=ap_color(row.bssid)),
        )

    fig.update_xaxes(
        range=[2399, 2485],
        tickvals=[channel_freq(c) for c in range(1, 14)],
        ticktext=[str(c) for c in range(1, 14)],
        title_text="Wi-Fi channel",
        showgrid=False,
    )
    dbm_ticks = [-100, -80, -60, -40, -30]
    fig.update_yaxes(
        range=[0, 80],
        tickvals=[t - FLOOR for t in dbm_ticks],
        ticktext=[f"{t}".replace("-", "−") for t in dbm_ticks],
        title_text="Signal (dBm)",
    )
    return _style(fig, 400)


# --- Channel load ------------------------------------------------------------
def channel_load_figure(cong: pd.DataFrame, suggested: int, three_d: bool = False) -> go.Figure:
    return _channel_load_3d(cong, suggested) if three_d else _channel_load_2d(cong, suggested)


def _channel_load_2d(cong: pd.DataFrame, suggested: int) -> go.Figure:
    """Bar per channel, coloured on an absolute load scale; suggested channel outlined."""
    outline = [MINT if c == suggested else "rgba(0,0,0,0)" for c in cong["channel"]]
    fig = go.Figure(
        go.Bar(
            x=cong["channel"],
            y=cong["congestion"],
            customdata=cong["ap_count"],
            marker=dict(
                color=cong["congestion"],
                colorscale=[[0, "#3A5A80"], [0.5, AMBER], [1, ROSE]],
                cmin=0,
                cmax=max(LOAD_SCALE_MAX, float(cong["congestion"].max())),
                line=dict(color=outline, width=2),
            ),
            hovertemplate=(
                "Channel %{x}<br>Load %{y:.2f}"
                "<br>%{customdata} AP(s) on this channel<extra></extra>"
            ),
        )
    )
    fig.update_xaxes(dtick=1, title_text="Wi-Fi channel", showgrid=False)
    fig.update_yaxes(title_text="Load score")
    fig.update_layout(bargap=0.25)
    return _style(fig, 300)


# Cuboid triangulation: vertices 0-3 are the bottom face, 4-7 the top face.
_BOX_I = [0, 0, 4, 4, 0, 0, 2, 2, 0, 0, 1, 1]
_BOX_J = [1, 2, 5, 6, 1, 5, 3, 7, 3, 7, 2, 6]
_BOX_K = [2, 3, 6, 7, 5, 4, 7, 6, 7, 4, 6, 5]


def _channel_load_3d(cong: pd.DataFrame, suggested: int) -> go.Figure:
    """Rotatable 3D pillar chart for channels 1-13 (height = load, label = AP count)."""
    fig = go.Figure()
    zmax = max(LOAD_SCALE_MAX, float(cong["congestion"].max()))
    half = 0.34
    lx, ly, lz, lt = [], [], [], []

    for row in cong.itertuples():
        ch = int(row.channel)
        val = float(row.congestion)
        ap_cnt = int(row.ap_count)
        is_rec = ch == int(suggested)
        h = max(val, 0.08 * zmax)  # keep a small base pad on empty channels

        if is_rec:
            color = MINT
        elif val <= 0:
            color = "#22324B"
        elif val >= LOAD_HIGH:
            color = ROSE
        elif val >= LOAD_MID:
            color = AMBER
        else:
            color = CYAN

        x0, x1, y0, y1 = ch - half, ch + half, -half, half
        fig.add_trace(
            go.Mesh3d(
                x=[x0, x1, x1, x0, x0, x1, x1, x0],
                y=[y0, y0, y1, y1, y0, y0, y1, y1],
                z=[0, 0, 0, 0, h, h, h, h],
                i=_BOX_I,
                j=_BOX_J,
                k=_BOX_K,
                color=color,
                opacity=0.95,
                flatshading=True,
                lighting=dict(ambient=0.65, diffuse=0.85, specular=0.35, roughness=0.4),
                hovertemplate=(
                    f"<b>Channel {ch}</b>{' (suggested)' if is_rec else ''}<br>"
                    f"Access points: {ap_cnt}<br>Load score: {val:.2f}<extra></extra>"
                ),
                showlegend=False,
            )
        )
        if is_rec:  # white outline on the top face
            fig.add_trace(
                go.Scatter3d(
                    x=[x0, x1, x1, x0, x0],
                    y=[y0, y0, y1, y1, y0],
                    z=[h * 1.01] * 5,
                    mode="lines",
                    line=dict(color="#FFFFFF", width=4),
                    hoverinfo="skip",
                    showlegend=False,
                )
            )
        if val > 0 or is_rec:
            lx.append(ch)
            ly.append(0)
            lz.append(h + zmax * 0.08)
            lt.append(f"★{ap_cnt}" if is_rec else f"{ap_cnt}")

    if lx:
        fig.add_trace(
            go.Scatter3d(
                x=lx, y=ly, z=lz, mode="text", text=lt,
                textfont=dict(color=TEXT, size=11), hoverinfo="skip", showlegend=False,
            )
        )

    plane = dict(gridcolor=GRID, showbackground=True)
    fig.update_layout(
        height=360,
        margin=dict(l=0, r=0, t=8, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT),
        uirevision="keep",  # keep the user's rotation across live refreshes
        scene=dict(
            bgcolor="rgba(22, 34, 49, 0.45)",
            xaxis=dict(
                title="Channel",
                tickvals=list(range(1, 14)),
                ticktext=[str(c) for c in range(1, 14)],
                backgroundcolor="rgba(11, 18, 33, 0.85)",
                color=MUTED,
                **plane,
            ),
            yaxis=dict(
                title="", showticklabels=False, range=[-1.1, 1.1],
                backgroundcolor="rgba(11, 18, 33, 0.85)", **plane,
            ),
            zaxis=dict(
                title="Load", range=[0, zmax * 1.25],
                backgroundcolor="rgba(22, 34, 49, 0.90)", color=MUTED, **plane,
            ),
            camera=dict(eye=dict(x=0.12, y=-2.15, z=0.95), center=dict(x=0, y=0, z=-0.12)),
            aspectratio=dict(x=2.2, y=0.65, z=0.95),
        ),
    )
    return fig


# --- Security split ----------------------------------------------------------
_SEC_COLORS = {
    "OPEN": ROSE,
    "WPA3": MINT,
    "WPA2": CYAN,
    "WPA": AMBER,
    "WEP": "#FF9F5A",
    "UNKNOWN": SLATE,
}


def security_figure(sec_counts: pd.DataFrame, three_d: bool = False) -> go.Figure:
    return _security_3d(sec_counts) if three_d else _security_2d(sec_counts)


def _security_2d(sec_counts: pd.DataFrame) -> go.Figure:
    """Donut of encryption types; open networks are drawn in the warning colour."""
    fig = go.Figure(
        go.Pie(
            labels=sec_counts["security"],
            values=sec_counts["count"],
            hole=0.62,
            sort=False,
            textinfo="value",
            marker=dict(
                colors=[_SEC_COLORS.get(s, SLATE) for s in sec_counts["security"]],
                line=dict(color=BG, width=2),
            ),
            hovertemplate="%{label}: %{value} AP(s)<extra></extra>",
        )
    )
    fig.add_annotation(
        text=f"<b>{int(sec_counts['count'].sum())}</b><br>networks",
        x=0.5, y=0.5, showarrow=False, font=dict(size=15, color=TEXT),
    )
    fig.update_layout(legend=dict(font=dict(size=12)))
    return _style(fig, 300)


def _security_3d(sec_counts: pd.DataFrame) -> go.Figure:
    """Rotatable 3D exploded pie of the encryption split."""
    fig = go.Figure()
    if sec_counts.empty or sec_counts["count"].sum() <= 0:
        return fig

    total = float(sec_counts["count"].sum())
    radius, height = 1.0, 0.36
    explode = 0.08 if len(sec_counts) > 1 else 0.0
    start = 0.0
    lx, ly, lz, lt = [], [], [], []

    for row in sec_counts.itertuples():
        label = str(row.security).upper()
        val = float(row.count)
        frac = val / total
        end = start + frac * 2.0 * math.pi
        mid = (start + end) / 2.0
        dx, dy = explode * math.cos(mid), explode * math.sin(mid)

        steps = max(14, int((end - start) / 0.08))
        angles = np.linspace(start, end, steps + 1)

        # Vertex 0: bottom centre, vertex 1: top centre, then (bottom, top) pairs on the rim.
        vx, vy, vz = [dx, dx], [dy, dy], [0.0, height]
        for theta in angles:
            px, py = dx + radius * math.cos(theta), dy + radius * math.sin(theta)
            vx += [px, px]
            vy += [py, py]
            vz += [0.0, height]

        i_idx, j_idx, k_idx = [], [], []
        for s in range(steps):
            b0, t0 = 2 + 2 * s, 3 + 2 * s
            b1, t1 = 2 + 2 * (s + 1), 3 + 2 * (s + 1)
            i_idx += [0, 1, b0, b0]  # bottom fan, top fan, outer wall (2 triangles)
            j_idx += [b0, t0, b1, t1]
            k_idx += [b1, t1, t1, t0]

        if len(sec_counts) > 1:  # radial side walls so exploded slices are solid
            b_end, t_end = 2 + 2 * steps, 3 + 2 * steps
            i_idx += [0, 0, 0, 0]
            j_idx += [1, 3, 1, t_end]
            k_idx += [3, 2, t_end, b_end]

        fig.add_trace(
            go.Mesh3d(
                x=vx, y=vy, z=vz, i=i_idx, j=j_idx, k=k_idx,
                color=_SEC_COLORS.get(label, VIOLET),
                opacity=0.96,
                flatshading=False,
                lighting=dict(ambient=0.65, diffuse=0.85, specular=0.45, roughness=0.35),
                name=f"{html.escape(label)} ({int(val)})",
                hovertemplate=(
                    f"<b>{html.escape(label)}</b><br>Access points: {int(val)} "
                    f"({frac * 100:.1f}%)<extra></extra>"
                ),
                showlegend=True,
            )
        )
        lx.append(dx + 0.56 * radius * math.cos(mid))
        ly.append(dy + 0.56 * radius * math.sin(mid))
        lz.append(height + 0.07)
        lt.append(f"<b>{html.escape(label)}</b><br>{frac * 100:.0f}%")
        start = end

    fig.add_trace(
        go.Scatter3d(
            x=lx, y=ly, z=lz, mode="text", text=lt,
            textfont=dict(color=TEXT, size=11), hoverinfo="skip", showlegend=False,
        )
    )

    hidden = dict(visible=False, showgrid=False, zeroline=False, showticklabels=False)
    fig.update_layout(
        height=360,
        margin=dict(l=0, r=0, t=8, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT),
        uirevision="keep",
        legend=dict(orientation="h", yanchor="bottom", y=0.0, xanchor="center", x=0.5,
                    font=dict(color=TEXT, size=11)),
        scene=dict(
            bgcolor="rgba(22, 34, 49, 0.45)",
            xaxis=dict(range=[-1.35, 1.35], **hidden),
            yaxis=dict(range=[-1.35, 1.35], **hidden),
            zaxis=dict(range=[-0.1, 0.85], **hidden),
            camera=dict(eye=dict(x=0.0, y=-1.55, z=1.22), center=dict(x=0, y=0, z=-0.05)),
            aspectratio=dict(x=1.15, y=1.15, z=0.55),
        ),
    )
    return fig


# --- Signal over time --------------------------------------------------------
def rssi_history_figure(history: pd.DataFrame, color: str) -> go.Figure:
    """Signal over time for one AP, on top of strong / fair / weak bands."""
    fig = go.Figure()
    for y0, y1, band, label in (
        (-55, -25, MINT, "strong"),
        (-70, -55, AMBER, "fair"),
        (-100, -70, ROSE, "weak"),
    ):
        fig.add_hrect(
            y0=y0, y1=y1, fillcolor=band, opacity=0.06, line_width=0, layer="below",
            annotation_text=label, annotation_position="top left",
            annotation_font=dict(size=11, color=MUTED),
        )
    fig.add_trace(
        go.Scatter(
            x=history["time"],
            y=history["rssi"],
            mode="lines+markers",
            line=dict(color=color, width=2.5, shape="spline", smoothing=0.5),
            marker=dict(size=5, color=color),
            hovertemplate="%{y} dBm<extra></extra>",
        )
    )
    fig.update_yaxes(range=[-100, -25], title_text="Signal (dBm)")
    fig.update_xaxes(showgrid=False)
    return _style(fig, 300)