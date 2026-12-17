"""Presentation-only formatting, Plotly styling, and shared result tables."""

import math
from numbers import Real

import pandas as pd
import streamlit as st


PALETTE = ("#087f78", "#3264c8", "#b85a20", "#7654a3", "#67788e", "#b34058")
INK = "#15233a"
MUTED = "#53677f"
MISSING = "—"


def _valid(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _signed(value, digits):
    return f"{value:,.{digits}f}".replace("-", "−")


def percent(value, digits=2):
    """Format a decimal return or weight as a percent."""
    return f"{_signed(value * 100, digits)}%" if _valid(value) else MISSING


def number(value, digits=2):
    return _signed(value, digits) if _valid(value) else MISSING


def money(value, currency="USD"):
    if not _valid(value):
        return MISSING
    symbol = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "C$"}.get(currency, f"{currency} ")
    sign = "−" if value < 0 else ""
    return f"{sign}{symbol}{abs(value):,.2f}"


def basis_points(value, digits=1):
    """Format a value already expressed in basis points."""
    return f"{_signed(value, digits)} bp" if _valid(value) else MISSING


def plot(fig, *, key=None, height=320):
    fig.update_layout(
        height=height, paper_bgcolor="white", plot_bgcolor="white", colorway=PALETTE,
        font={"family": "Inter, system-ui, sans-serif", "color": INK, "size": 12},
        margin={"l": 20, "r": 21, "t": 22, "b": 20},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.03, "x": 0},
        hoverlabel={"bgcolor": INK, "font_color": "white"},
    )
    fig.update_xaxes(gridcolor="#edf1f6", zerolinecolor="#d5dee9", automargin=True)
    fig.update_yaxes(gridcolor="#edf1f6", zerolinecolor="#d5dee9", automargin=True)
    st.plotly_chart(fig, width="stretch", key=key,
                    config={"displaylogo": False, "responsive": True, "scrollZoom": False})


def table(rows, *, key=None, percent_columns=(), money_columns=(), currency="USD"):
    frame = rows.copy() if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    if frame.empty:
        st.caption("No rows available for this result.")
        return
    for column in percent_columns:
        if column in frame:
            frame[column] = frame[column].map(percent)
    for column in money_columns:
        if column in frame:
            frame[column] = frame[column].map(lambda value: money(value, currency))
    st.dataframe(frame, width="stretch", hide_index=True, key=key)
