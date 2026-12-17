"""Static styles for the research workspace."""

CSS = """
<style>
  :root { --lab-ink: #15233a; --lab-muted: #54677f; --lab-line: #dfe7f0; }
  .stApp { background: #f3f6fa; }
  [data-testid="stHeader"] { background: #f3f6fa; }
  [data-testid="stMainBlockContainer"] { max-width: 1420px; padding: 4rem 2.55rem 3rem; }
  [data-testid="stSidebar"] { border-right: 1px solid #20334a; }
  [data-testid="stSidebarContent"] { background: #101d2f; }
  [data-testid="stSidebarUserContent"] { padding: 2rem 1.25rem; }
  [data-testid="stSidebar"] p, [data-testid="stSidebar"] label { color: #edf4fb; }
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"] p { color: #b2c5d9; }
  [data-testid="stSidebar"] [role="radiogroup"] { gap: .2rem; }
  [data-testid="stSidebar"] [role="radiogroup"] label {
    padding: .42rem .58rem; border-radius: 8px; min-height: 2rem; width: 100%;
    border: 1px solid transparent;
  }
  [data-testid="stSidebar"] [role="radiogroup"] label:hover { background: #1a2c43; }
  [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
    background: #203850; border-color: #38556a;
  }
  .lab-brand { display: flex; gap: .73rem; align-items: center; margin-bottom: 1.7rem; }
  .lab-logo {
    display: grid; width: 2.25rem; height: 2.25rem; align-items: center; justify-items: center;
    background: #8adcd0; color: #0c2930; border-radius: .63rem; font-weight: 800;
    font-size: 1.05rem; letter-spacing: -.1em; flex-shrink: 0;
  }
  .lab-brand-name { color: #f1f6fb; font-weight: 700; line-height: 1.25; font-size: .99rem; }
  .lab-sub { color: #a7bbd0; font-size: .75rem; margin-top: .2rem; }
  .lab-title { margin: .25rem 0 .35rem; letter-spacing: -.052em; color: var(--lab-ink); font-size: clamp(1.9rem, 4vw, 2.8rem); line-height: 1.08; }
  .lab-description { color: var(--lab-muted); line-height: 1.45; font-size: .92rem; margin: 0 0 .4rem; }
  [data-testid="stMetric"] {
    background: #ffffff; border: 1px solid var(--lab-line); border-radius: 12px;
    padding: .88rem 1rem; box-shadow: 0 1px 3px #1b324510;
  }
  [data-testid="stMetricLabel"] p { font-size: .84rem; color: var(--lab-muted); }
  [data-testid="stMetricValue"] { color: var(--lab-ink); font-size: 1.8rem; font-weight: 670; letter-spacing: -.036em; }
  [data-testid="stVerticalBlockBorderWrapper"] { border-radius: 13px; }
  [data-testid="stPlotlyChart"] { border-radius: 10px; overflow: hidden; }
  [data-testid="stTabs"] [role="tab"] { font-weight: 600; }
  @media (max-width: 760px) {
    [data-testid="stMainBlockContainer"] { padding: 4rem 1rem 2rem; }
    [data-testid="stMetricValue"] { font-size: 1.45rem; }
  }
</style>
"""
