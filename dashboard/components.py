"""CLINIQ enterprise healthcare SaaS design system and leak-proof Plotly components."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

import plotly.graph_objects as go
import streamlit as st

# Premium Dark Navy + Teal + White + Light Grey palette
NAVY = "#101D35"
NAVY_MID = "#1B2E4E"
NAVY_SOFT = "#263F66"
TEAL = "#14B8A6"
TEAL_DARK = "#0D9488"
TEAL_SOFT = "#CCFBF1"
TEAL_BG = "#F0FDFA"
SLATE = "#475569"
MUTED = "#64748B"
BG_PAGE = "#F4F6F9"
BG_CARD = "#FFFFFF"
BORDER = "#E2E8F0"
BORDER_SUBTLE = "#EDF2F7"
GREEN = "#059669"
GREEN_BG = "#ECFDF5"
AMBER = "#B45309"
AMBER_BG = "#FFFBEB"
RED = "#DC2626"
RED_BG = "#FEF2F2"
SUPPRESSED_BAR = "#CBD5E1"


def inject_theme_css() -> None:
    """Apply CLINIQ's dark-navy sidebar, white/light-grey workspace, teal-accent SaaS theme."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap');

        html, body, [class*="css"] {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            color: {NAVY};
        }}

        /* Main light-grey canvas */
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
            background-color: {BG_PAGE};
            color: {NAVY};
        }}

        [data-testid="stHeader"] {{
            background-color: {BG_PAGE} !important;
            border-bottom: 1px solid {BORDER_SUBTLE};
        }}

        [data-testid="stHeader"] * {{
            color: {NAVY} !important;
        }}

        .main .block-container {{
            padding-top: 1.25rem;
            padding-bottom: 2.75rem;
            max-width: 1320px;
        }}

        /* Force crisp dark-navy text in main content markdown */
        [data-testid="stMain"] .stMarkdown h1,
        [data-testid="stMain"] .stMarkdown h2,
        [data-testid="stMain"] .stMarkdown h3,
        [data-testid="stMain"] .stMarkdown h4,
        [data-testid="stMain"] .stMarkdown p,
        [data-testid="stMain"] .stMarkdown li {{
            color: {NAVY};
        }}

        [data-testid="stMain"] .stMarkdown code {{
            font-family: 'JetBrains Mono', monospace;
            color: {NAVY} !important;
            background-color: #E6F7F5 !important;
            border: 1px solid #B7EAE3;
            padding: 0.1rem 0.35rem;
            border-radius: 5px;
            font-size: 0.84em;
        }}

        [data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] * {{
            color: {NAVY} !important;
            font-weight: 600;
            font-size: 0.85rem;
        }}

        /* Elegant dark navy sidebar */
        section[data-testid="stSidebar"] {{
            background: linear-gradient(180deg, {NAVY} 0%, #0C172B 100%) !important;
            border-right: 1px solid rgba(255, 255, 255, 0.08);
        }}

        section[data-testid="stSidebar"] > div {{
            padding-top: 1.2rem;
        }}

        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] span,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] div {{
            color: #E2E8F0;
        }}

        /* Sidebar radio nav styled like SaaS menu pills */
        section[data-testid="stSidebar"] div[role="radiogroup"] {{
            gap: 0.3rem;
        }}

        section[data-testid="stSidebar"] div[role="radiogroup"] label {{
            background: transparent;
            border: 1px solid transparent;
            border-radius: 9px;
            padding: 0.58rem 0.8rem;
            margin: 0;
            transition: background 0.15s ease, border-color 0.15s ease;
            cursor: pointer;
            width: 100%;
        }}

        section[data-testid="stSidebar"] div[role="radiogroup"] label:hover {{
            background: rgba(20, 184, 166, 0.12);
            border-color: rgba(20, 184, 166, 0.22);
        }}

        section[data-testid="stSidebar"] div[role="radiogroup"] label[data-checked="true"],
        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {{
            background: rgba(20, 184, 166, 0.18) !important;
            border-color: rgba(20, 184, 166, 0.45) !important;
        }}

        section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) p {{
            color: #FFFFFF !important;
            font-weight: 700 !important;
        }}

        section[data-testid="stSidebar"] div[role="radiogroup"] label p {{
            font-size: 0.9rem !important;
            font-weight: 500 !important;
            color: #CBD5E1 !important;
            margin: 0 !important;
        }}

        /* Hide default radio circle inside sidebar nav */
        section[data-testid="stSidebar"] div[role="radiogroup"] label > div:first-child {{
            display: none !important;
        }}

        section[data-testid="stSidebar"] hr {{
            border-color: rgba(255, 255, 255, 0.1) !important;
            margin: 1rem 0;
        }}

        /* Top bar header */
        .cq-topbar {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 14px;
            padding: 1.05rem 1.4rem;
            margin-bottom: 1.15rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            box-shadow: 0 1px 3px rgba(16, 29, 53, 0.04);
        }}

        .cq-topbar-left {{
            display: flex;
            flex-direction: column;
            gap: 0.18rem;
        }}

        .cq-eyebrow {{
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: {TEAL_DARK} !important;
        }}

        .cq-page-title {{
            font-size: 1.55rem !important;
            font-weight: 800 !important;
            color: {NAVY} !important;
            letter-spacing: -0.02em;
            line-height: 1.2 !important;
            margin: 0 !important;
            padding: 0 !important;
        }}

        .cq-page-sub {{
            font-size: 0.86rem !important;
            color: {SLATE} !important;
            margin: 0 !important;
        }}

        .cq-status-group {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }}

        /* Welcome / Hero banner */
        .cq-welcome {{
            background: {NAVY};
            color: #FFFFFF !important;
            border-radius: 16px;
            padding: 1.65rem 2rem;
            margin-bottom: 1.15rem;
            border: 1px solid {NAVY_MID};
            box-shadow: 0 10px 24px rgba(16, 29, 53, 0.12);
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1.5rem;
        }}

        .cq-welcome-title {{
            font-size: 1.45rem;
            font-weight: 800;
            color: #FFFFFF !important;
            letter-spacing: -0.02em;
            margin: 0.25rem 0 0.45rem 0;
        }}

        .cq-welcome-sub {{
            font-size: 0.9rem;
            color: #CBD5E1 !important;
            margin: 0;
            max-width: 720px;
            line-height: 1.5;
        }}

        .cq-welcome-stat {{
            background: rgba(20, 184, 166, 0.12);
            border: 1px solid rgba(20, 184, 166, 0.45);
            border-radius: 14px;
            padding: 1rem 1.45rem;
            text-align: center;
            min-width: 195px;
        }}

        .cq-welcome-stat-label {{
            font-size: 0.68rem;
            font-weight: 700;
            letter-spacing: 0.1em;
            text-transform: uppercase;
            color: #5EEAD4 !important;
        }}

        .cq-welcome-stat-num {{
            font-size: 2.55rem;
            font-weight: 800;
            color: #FFFFFF !important;
            line-height: 1.05;
            margin: 0.2rem 0;
        }}

        .cq-welcome-stat-sub {{
            font-size: 0.76rem;
            color: #CCFBF1 !important;
        }}

        /* KPI Cards */
        .cq-kpi {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-top: 3px solid {NAVY};
            border-radius: 12px;
            padding: 1.1rem 1.2rem;
            box-shadow: 0 2px 6px rgba(16, 29, 53, 0.04);
            height: 100%;
        }}

        .cq-kpi-teal {{
            border-top: 3px solid {TEAL};
        }}

        .cq-kpi-label {{
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: {MUTED} !important;
            margin-bottom: 0.4rem;
        }}

        .cq-kpi-value {{
            font-size: 1.68rem;
            font-weight: 800;
            color: {NAVY} !important;
            letter-spacing: -0.02em;
            line-height: 1.1;
            margin-bottom: 0.25rem;
        }}

        .cq-kpi-value-teal {{
            color: {TEAL_DARK} !important;
        }}

        .cq-kpi-sub {{
            font-size: 0.76rem;
            color: {SLATE} !important;
        }}

        /* Generic Card */
        .cq-card {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1.2rem 1.35rem;
            box-shadow: 0 1px 4px rgba(16, 29, 53, 0.04);
            margin-bottom: 0.9rem;
            color: {NAVY} !important;
        }}

        .cq-card-title {{
            font-size: 0.92rem;
            font-weight: 700;
            color: {NAVY} !important;
            margin-bottom: 0.45rem;
        }}

        .cq-card b, .cq-card li, .cq-card p, .cq-card span {{
            color: {NAVY};
        }}

        .cq-section-head {{
            font-size: 0.98rem;
            font-weight: 700;
            color: {NAVY} !important;
            margin: 1.15rem 0 0.6rem 0;
            display: flex;
            align-items: center;
            gap: 0.45rem;
            letter-spacing: -0.01em;
        }}

        .cq-section-bar {{
            display: inline-block;
            width: 4px;
            height: 16px;
            background: {TEAL};
            border-radius: 2px;
        }}

        /* Badges */
        .cq-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
            padding: 0.24rem 0.68rem;
            border-radius: 999px;
            font-size: 0.7rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            white-space: nowrap;
        }}

        .cq-badge-pass {{ background: {GREEN_BG}; color: {GREEN} !important; border: 1px solid #A7F3D0; }}
        .cq-badge-teal {{ background: {TEAL_BG}; color: {TEAL_DARK} !important; border: 1px solid #99F6E4; }}
        .cq-badge-navy {{ background: #E2E8F0; color: {NAVY} !important; border: 1px solid #CBD5E1; }}
        .cq-badge-warn {{ background: {AMBER_BG}; color: {AMBER} !important; border: 1px solid #FDE68A; }}
        .cq-badge-fail {{ background: {RED_BG}; color: {RED} !important; border: 1px solid #FECACA; }}

        /* Step Flow (Eligibility Criteria & Ingestion Pipeline) */
        .cq-flow-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
            gap: 0.7rem;
            margin-bottom: 1rem;
        }}

        .cq-step {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 0.9rem 1rem;
            box-shadow: 0 1px 3px rgba(16, 29, 53, 0.03);
            position: relative;
        }}

        .cq-step-active {{
            border-color: {TEAL};
            background: {TEAL_BG};
        }}

        .cq-step-num {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 22px;
            height: 22px;
            border-radius: 6px;
            background: {NAVY};
            color: #FFFFFF !important;
            font-size: 0.7rem;
            font-weight: 700;
            margin-bottom: 0.45rem;
        }}

        .cq-step-active .cq-step-num {{
            background: {TEAL_DARK};
        }}

        .cq-step-title {{
            font-size: 0.8rem;
            font-weight: 700;
            color: {NAVY} !important;
            line-height: 1.3;
        }}

        .cq-step-meta {{
            font-size: 0.72rem;
            color: {SLATE} !important;
            margin-top: 0.2rem;
        }}

        .cq-step-val {{
            font-size: 1.25rem;
            font-weight: 800;
            color: {NAVY} !important;
            margin-top: 0.35rem;
        }}

        .cq-step-active .cq-step-val {{
            color: {TEAL_DARK} !important;
        }}

        /* Callout Box */
        .cq-callout {{
            background: {TEAL_BG};
            border: 1px solid #99F6E4;
            border-left: 4px solid {TEAL_DARK};
            border-radius: 10px;
            padding: 0.95rem 1.2rem;
            margin-bottom: 0.95rem;
            color: {NAVY} !important;
            font-size: 0.86rem;
            line-height: 1.55;
        }}

        /* API Endpoint Cards */
        .cq-endpoint {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 1.05rem 1.25rem;
            margin-bottom: 0.75rem;
            box-shadow: 0 1px 3px rgba(16, 29, 53, 0.03);
        }}

        .cq-endpoint-top {{
            display: flex;
            align-items: center;
            gap: 0.65rem;
            flex-wrap: wrap;
            margin-bottom: 0.35rem;
        }}

        .cq-method {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.7rem;
            font-weight: 700;
            padding: 0.22rem 0.58rem;
            border-radius: 6px;
            letter-spacing: 0.05em;
        }}

        .cq-get {{ background: {TEAL_BG}; color: {TEAL_DARK} !important; border: 1px solid #99F6E4; }}
        .cq-post {{ background: #E0E7FF; color: #1E3A8A !important; border: 1px solid #C7D2FE; }}

        .cq-path {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.9rem;
            font-weight: 600;
            color: {NAVY} !important;
        }}

        .cq-endpoint-desc {{
            font-size: 0.84rem;
            color: {SLATE} !important;
            margin: 0.2rem 0 0 0;
        }}

        /* Security Status Tile */
        .cq-sec-row {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-left: 3px solid {TEAL};
            border-radius: 10px;
            padding: 0.9rem 1.15rem;
            margin-bottom: 0.55rem;
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 1rem;
        }}

        .cq-sec-title {{
            font-size: 0.88rem;
            font-weight: 700;
            color: {NAVY} !important;
        }}

        .cq-sec-detail {{
            font-size: 0.78rem;
            color: {SLATE} !important;
            margin-top: 0.2rem;
        }}

        /* Chart card framing */
        div[data-testid="stPlotlyChart"] {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 12px;
            padding: 0.35rem 0.45rem 0.15rem 0.45rem;
            box-shadow: 0 1px 4px rgba(16, 29, 53, 0.04);
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def badge_html(text: str, variant: str = "teal") -> str:
    cls = {
        "pass": "cq-badge-pass",
        "teal": "cq-badge-teal",
        "navy": "cq-badge-navy",
        "warn": "cq-badge-warn",
        "fail": "cq-badge-fail",
    }.get(variant, "cq-badge-teal")
    return f'<span class="cq-badge {cls}">{text}</span>'


def render_topbar(
    eyebrow: str,
    title: str,
    subtitle: str,
    badges: Optional[List[tuple[str, str]]] = None,
) -> None:
    badge_markup = "".join(badge_html(text, var) for text, var in (badges or []))
    st.markdown(
        f"""
        <div class="cq-topbar">
            <div class="cq-topbar-left">
                <span class="cq-eyebrow">{eyebrow}</span>
                <h1 class="cq-page-title">{title}</h1>
                <p class="cq-page-sub">{subtitle}</p>
            </div>
            <div class="cq-status-group">{badge_markup}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_section_heading(title: str) -> None:
    st.markdown(
        f'<div class="cq-section-head"><span class="cq-section-bar"></span>{title}</div>',
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str,
    sub: str = "",
    accent: bool = False,
) -> None:
    card_cls = "cq-kpi cq-kpi-teal" if accent else "cq-kpi"
    val_cls = "cq-kpi-value cq-kpi-value-teal" if accent else "cq-kpi-value"
    safe_val = str(value).replace("<", "&lt;").replace(">", "&gt;")
    safe_sub = str(sub).replace("<", "&lt;").replace(">", "&gt;")
    st.markdown(
        f"""
        <div class="{card_cls}">
            <div class="cq-kpi-label">{label}</div>
            <div class="{val_cls}">{safe_val}</div>
            <div class="cq-kpi-sub">{safe_sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_step_flow(steps: List[Dict[str, Any]]) -> None:
    cards = []
    for i, step in enumerate(steps, start=1):
        active_cls = " cq-step-active" if step.get("active") else ""
        val_html = (
            f'<div class="cq-step-val">{step["value"]}</div>'
            if step.get("value") is not None
            else ""
        )
        cards.append(
            f'<div class="cq-step{active_cls}">'
            f'<div class="cq-step-num">{i}</div>'
            f'<div class="cq-step-title">{step["title"]}</div>'
            f'<div class="cq-step-meta">{step.get("meta", "")}</div>'
            f"{val_html}"
            f"</div>"
        )
    st.markdown(f'<div class="cq-flow-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def render_endpoint_card(
    method: str,
    path: str,
    summary: str,
    privacy_tag: str,
) -> None:
    m_upper = method.upper()
    m_cls = "cq-get" if m_upper == "GET" else "cq-post"
    st.markdown(
        f"""
        <div class="cq-endpoint">
            <div class="cq-endpoint-top">
                <span class="cq-method {m_cls}">{m_upper}</span>
                <span class="cq-path">{path}</span>
                {badge_html(privacy_tag, 'teal')}
            </div>
            <p class="cq-endpoint-desc">{summary}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _apply_plotly_theme(
    fig: go.Figure,
    height: int = 330,
    title: Optional[str] = None,
) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        title=dict(
            text=f"<b>{title}</b>" if title else None,
            font=dict(size=13.5, color=NAVY, family="Inter"),
            x=0.01,
        )
        if title
        else None,
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color=NAVY, family="Inter", size=12),
        legend=dict(font=dict(color=NAVY, family="Inter", size=11.5)),
        height=height,
        margin=dict(l=14, r=22, t=44 if title else 16, b=18),
        xaxis=dict(
            gridcolor="#EEF2F6",
            zeroline=False,
            linecolor=BORDER,
            tickfont=dict(color=NAVY, size=11),
            title_font=dict(color=NAVY, size=11.5),
        ),
        yaxis=dict(
            gridcolor="#EEF2F6",
            zeroline=False,
            linecolor=BORDER,
            tickfont=dict(color=NAVY, size=11),
            title_font=dict(color=NAVY, size=11.5),
            automargin=True,
        ),
    )
    return fig


def chart_table_volumes(tables: Dict[str, Dict[str, Any]]) -> go.Figure:
    """Plot accepted/rejected table volumes without exposing suppressed (<k) counts."""
    names = [t.capitalize() for t in tables.keys()]
    acc_plot: List[int] = []
    acc_text: List[str] = []
    rej_plot: List[int] = []
    rej_text: List[str] = []

    for t in tables.values():
        a_val = t["accepted_rows"]
        r_val = t["rejected_rows"]
        if isinstance(a_val, int):
            acc_plot.append(a_val)
            acc_text.append(f"{a_val:,}")
        else:
            acc_plot.append(0)
            acc_text.append(f"{a_val} (suppressed)")

        if isinstance(r_val, int):
            rej_plot.append(r_val)
            rej_text.append(f"{r_val:,}")
        else:
            rej_plot.append(0)
            rej_text.append(f"{r_val} (suppressed)")

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Accepted",
            x=names,
            y=acc_plot,
            text=acc_text,
            textposition="none",
            hovertemplate="<b>%{x}</b><br>Accepted: %{text}<extra></extra>",
            marker=dict(color=NAVY, line=dict(width=0)),
        )
    )
    fig.add_trace(
        go.Bar(
            name="Rejected",
            x=names,
            y=rej_plot,
            text=rej_text,
            textposition="none",
            hovertemplate="<b>%{x}</b><br>Rejected: %{text}<extra></extra>",
            marker=dict(color=TEAL, line=dict(width=0)),
        )
    )
    fig.update_layout(
        barmode="stack",
        bargap=0.38,
        legend=dict(orientation="h", y=1.13, x=0.68, font=dict(color=NAVY)),
    )
    return _apply_plotly_theme(fig, height=320, title="Records Processed by Table")


def chart_acceptance_donut(accepted: Union[int, str], rejected: Union[int, str]) -> go.Figure:
    """Plot overall acceptance donut; refuses to compute ratio if either count is suppressed."""
    if not isinstance(accepted, int) or not isinstance(rejected, int):
        fig = go.Figure()
        fig.add_annotation(
            text="Exact ratio suppressed<br>(count below privacy threshold)",
            x=0.5,
            y=0.5,
            showarrow=False,
            font=dict(size=13.5, color=NAVY, family="Inter"),
        )
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return _apply_plotly_theme(fig, height=320, title="Data Quality Rate")

    rate = accepted / max(accepted + rejected, 1) * 100.0
    fig = go.Figure(
        data=[
            go.Pie(
                labels=["Accepted", "Rejected"],
                values=[accepted, rejected],
                hole=0.72,
                marker=dict(colors=[TEAL, NAVY]),
                textinfo="none",
                hovertemplate="<b>%{label}</b><br>Records: %{value:,}<br>Share: %{percent}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        showlegend=True,
        legend=dict(orientation="h", y=-0.04, x=0.25, font=dict(color=NAVY)),
        annotations=[
            dict(
                text=f"<b>{rate:.2f}%</b><br><span style='font-size:11px;color:{MUTED};'>Accepted</span>",
                x=0.5,
                y=0.5,
                font=dict(size=20, color=NAVY, family="Inter"),
                showarrow=False,
            )
        ],
    )
    return _apply_plotly_theme(fig, height=320, title="Data Quality Rate")


def chart_cohort_funnel(funnel: List[Dict[str, Any]]) -> go.Figure:
    """Plot cohort funnel without passing any suppressed count (<k) into Plotly data or tooltips."""
    stages = [item["stage"] for item in funnel]
    raw_counts = [item["count"] for item in funnel]

    if not all(isinstance(c, int) for c in raw_counts):
        return chart_horizontal_bars(
            stages,
            [v if isinstance(v, int) else str(v) for v in raw_counts],
            "Cohort Qualification Funnel (Small Cells Suppressed)",
            color=TEAL,
            height=390,
        )

    fig = go.Figure(
        go.Funnel(
            y=stages,
            x=raw_counts,
            textinfo="value+percent initial",
            textfont=dict(color="#FFFFFF", size=11.5, family="Inter"),
            hovertemplate="<b>%{y}</b><br>Patients: %{x:,}<extra></extra>",
            marker=dict(
                color=[
                    "#101D35",
                    "#172B4D",
                    "#1E3A5F",
                    "#1D4E6E",
                    "#16657A",
                    "#0F7F88",
                    "#0D9488",
                    "#14B8A6",
                ][: len(stages)]
            ),
            connector=dict(line=dict(color="#E2E8F0", width=1)),
        )
    )
    fig.update_layout(margin=dict(l=8, r=18, t=44, b=14))
    return _apply_plotly_theme(fig, height=390, title="Cohort Qualification Funnel")


def chart_horizontal_bars(
    labels: List[str],
    values: List[Union[int, str]],
    title: str,
    color: str = TEAL,
    height: int = 300,
) -> go.Figure:
    """Render horizontal bars while safely suppressing non-numeric small-cell tokens (e.g. '<10').

    Suppressed entries receive plotted value 0, muted slate color, and explicit
    label/hover text showing only the suppression token — raw counts never enter
    chart JSON, bar lengths, or tooltips.
    """
    plot_values: List[int] = []
    text_labels: List[str] = []
    bar_colors: List[str] = []
    for v in values:
        if isinstance(v, int) and not isinstance(v, bool):
            plot_values.append(v)
            text_labels.append(f"{v:,}")
            bar_colors.append(color)
        else:
            plot_values.append(0)
            text_labels.append(f"{v} (suppressed)")
            bar_colors.append(SUPPRESSED_BAR)

    fig = go.Figure(
        go.Bar(
            x=plot_values,
            y=labels,
            orientation="h",
            marker=dict(color=bar_colors, line=dict(width=0)),
            text=text_labels,
            textposition="outside",
            cliponaxis=False,
            textfont=dict(color=NAVY, size=11, family="Inter"),
            hovertemplate="<b>%{y}</b><br>Count: %{text}<extra></extra>",
        )
    )
    max_val = max(plot_values) if plot_values else 0
    if max_val == 0:
        fig.update_xaxes(range=[0, 1], showticklabels=False)
    else:
        fig.update_xaxes(range=[0, max_val * 1.32])
    fig.update_layout(yaxis=dict(autorange="reversed"), bargap=0.32)
    return _apply_plotly_theme(fig, height=height, title=title)
