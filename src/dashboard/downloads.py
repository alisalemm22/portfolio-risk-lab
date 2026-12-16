"""Deliver user reports through the current Streamlit session's WebSocket."""

from base64 import b64encode

import streamlit as st


# Standard Streamlit downloads get a server-wide media URL. Keep report bytes
# on the session transport and create a short-lived download in the browser.
_download = st.components.v2.component(
    "portfolio_risk_report_download",
    html='<button type="button"></button>',
    css="""
    button {
        background: var(--st-background-color, white);
        color: var(--st-text-color, #15233a);
        border: 1px solid var(--st-border-color, #ccd6e0);
        border-radius: .5rem;
        cursor: pointer;
        font: inherit;
        min-height: 2.5rem;
        padding: .35rem .8rem;
    }
    button:hover, button:focus-visible { border-color: var(--st-primary-color, #087f78); }
    """,
    js="""
    export default function ({ parentElement, data }) {
        const button = parentElement.querySelector("button");
        button.textContent = data.label;
        button.onclick = () => {
            const bytes = Uint8Array.from(atob(data.content), value => value.charCodeAt(0));
            const url = URL.createObjectURL(new Blob([bytes], { type: data.mime }));
            const link = document.createElement("a");
            link.href = url;
            link.download = data.filename;
            document.body.append(link);
            link.click();
            link.remove();
            window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        };
    }
    """,
)


def download_report(label, data, *, filename, mime, key):
    """Download fixed JSON or CSV bytes, using no public media endpoint."""
    _download(
        data={"label": label, "filename": filename, "mime": mime, "content": b64encode(data).decode("ascii")},
        key=key,
    )
