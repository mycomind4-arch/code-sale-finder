"""
CodeSale Finder — Streamlit dashboard.

Four screens:
  1. Dashboard       — summary stats
  2. Property List   — searchable/filterable table with classifications
  3. Property Detail — event timeline + evidence
  4. Export           — CSV, evidence report, SQLite backup

Run with:
    streamlit run app.py
"""
import streamlit as st
import pandas as pd
import sqlite3
import shutil
from pathlib import Path
from datetime import datetime

from database import init_db, get_connection, DEFAULT_DB_PATH, get_property_timeline, get_evidence_for_property
from classifier import classify_all, CLASSIFICATION_LABELS, classify_property
from matcher import run_all_matching
from csv_safety import safe_csv_cell

# ── Page config ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="CodeSale Finder",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Init DB ───────────────────────────────────────────────────────────────────

db_path = init_db()


# ── Sidebar navigation ───────────────────────────────────────────────────────

st.sidebar.title("CodeSale Finder")
st.sidebar.markdown("*Humboldt County code-enforcement → ownership-change tracker*")

screen = st.sidebar.radio("Navigate", ["Dashboard", "Property List", "Property Detail", "Export"])

st.sidebar.markdown("---")

# Re-run matching / classification button
if st.sidebar.button("🔄 Re-run matching"):
    with get_connection(db_path) as conn:
        result = run_all_matching(conn)
    st.sidebar.success(
        f"Linked {result['apn_links']} by APN, {result['address_links']} by address."
    )
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.caption("One job: find properties that changed ownership after a code-enforcement notice.")


# ── Shared helper ────────────────────────────────────────────────────────────

@st.cache_data(ttl=30)
def get_all_classifications() -> list[dict]:
    """Classify every property (cached briefly to avoid recompute on every render)."""
    with get_connection(db_path) as conn:
        return classify_all(conn)


# ── Screen 1: Dashboard ──────────────────────────────────────────────────────

if screen == "Dashboard":
    st.title("📊 Dashboard")

    results = get_all_classifications()

    # Count classifications
    total = len(results)
    counts = {cls: 0 for cls in CLASSIFICATION_LABELS}
    for r in results:
        counts[r["classification"]] = counts.get(r["classification"], 0) + 1

    # Stat tiles
    col1, col2, col3 = st.columns(3)
    col1.metric("Code-enforcement properties", total)
    col2.metric("Properties later transferred",
                counts.get("confirmed_government_taking", 0) +
                counts.get("tax_sale_after_code_enforcement", 0) +
                counts.get("possible_pressured_sale", 0) +
                counts.get("ownership_change_after_notice_cause_unknown", 0))
    col3.metric("Owner retained", counts.get("owner_retained_property", 0))

    st.markdown("")

    col4, col5, col6 = st.columns(3)
    col4.metric("Tax-sold properties", counts.get("tax_sale_after_code_enforcement", 0))
    col5.metric("Confirmed government takings", counts.get("confirmed_government_taking", 0))
    col6.metric("Possible pressured sales", counts.get("possible_pressured_sale", 0))

    st.markdown("---")

    # Breakdown table
    st.subheader("Classification breakdown")
    breakdown = pd.DataFrame([
        {"Classification": CLASSIFICATION_LABELS.get(k, k), "Count": v}
        for k, v in counts.items() if v > 0
    ])
    if not breakdown.empty:
        st.dataframe(breakdown, use_container_width=True, hide_index=True)
    else:
        st.info("No data yet. Import code-enforcement cases, transfers, and tax-sale records to see results here.")


# ── Screen 2: Property List ──────────────────────────────────────────────────

elif screen == "Property List":
    st.title("📋 Property List")

    results = get_all_classifications()

    if not results:
        st.info("No properties in the database yet. Import data to get started.")
    else:
        df = pd.DataFrame(results)
        df["Classification"] = df["classification"].map(CLASSIFICATION_LABELS).fillna(df["classification"])
        df["Transfer type"] = df["transfer_type"].fillna("—")
        df["Transfer date"] = df["transfer_date"].fillna("—")
        df["Notice date"] = df["first_notice_date"].fillna("—")

        # Filters
        with st.expander("🔍 Filters", expanded=True):
            col1, col2, col3, col4 = st.columns(4)

            search = col1.text_input("Search APN / address / owner", "")

            class_filter = col2.multiselect(
                "Classification",
                options=sorted(df["Classification"].unique()),
                default=[],
            )

            transfer_filter = col3.multiselect(
                "Transfer type",
                options=sorted(df["Transfer type"].unique()),
                default=[],
            )

            year_options = sorted(
                [y[:4] for y in df["Transfer date"] if y and y != "—"],
                reverse=True,
            )
            year_filter = col4.multiselect("Transfer year", options=year_options, default=[])

        # Apply filters
        filtered = df.copy()
        if search:
            mask = (
                filtered["apn"].str.contains(search, case=False, na=False) |
                filtered["address"].str.contains(search, case=False, na=False)
            )
            filtered = filtered[mask]
        if class_filter:
            filtered = filtered[filtered["Classification"].isin(class_filter)]
        if transfer_filter:
            filtered = filtered[filtered["Transfer type"].isin(transfer_filter)]
        if year_filter:
            filtered = filtered[filtered["Transfer date"].str[:4].isin(year_filter)]

        # Display table
        display_cols = ["apn", "address", "Notice date", "transfer_type", "Transfer date", "Classification"]
        st.dataframe(
            filtered[display_cols].rename(columns={
                "apn": "APN / Property",
                "address": "Address",
                "transfer_type": "Transfer type",
            }),
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
        )

        # Select a property for detail view
        if len(filtered) > 0:
            st.markdown("---")
            selected_apn = st.selectbox(
                "Select a property to view timeline",
                options=filtered["apn"].tolist(),
            )
            if selected_apn:
                st.session_state["selected_property_apn"] = selected_apn
                if st.button("View property detail →"):
                    st.switch_page("app.py")  # stays on same page; user can navigate


# ── Screen 3: Property Detail ────────────────────────────────────────────────

elif screen == "Property Detail":
    st.title("🗂️ Property Detail")

    results = get_all_classifications()
    if not results:
        st.info("No properties in the database.")
    else:
        # Property selector
        apn_options = [r["apn"] for r in results]
        selected_apn = st.selectbox("Select property", apn_options)

        if selected_apn:
            with get_connection(db_path) as conn:
                prop = conn.execute(
                    "SELECT * FROM properties WHERE apn = ?", (selected_apn,)
                ).fetchone()

                if prop:
                    # Header
                    st.subheader(prop["address"] or selected_apn)
                    st.caption(f"APN: {prop['apn']}  •  {prop['city'] or ''}, {prop['state'] or 'CA'}")

                    # Classification badge
                    cls = classify_property(prop["id"], conn)
                    label = CLASSIFICATION_LABELS.get(cls["classification"], cls["classification"])
                    if cls["classification"] == "confirmed_government_taking":
                        st.error(f"🔴 {label}")
                    elif cls["classification"] == "tax_sale_after_code_enforcement":
                        st.warning(f"🟠 {label}")
                    elif cls["classification"] == "possible_pressured_sale":
                        st.info(f"🟡 {label}")
                    elif cls["classification"] == "ownership_change_after_notice_cause_unknown":
                        st.info(f"⚪ {label}")
                    else:
                        st.success(f"🟢 {label}")

                    st.markdown(f"*{cls['reasoning']}*")

                    # Key facts
                    col1, col2, col3, col4 = st.columns(4)
                    col1.metric("First notice", cls["first_notice_date"] or "—")
                    col2.metric("Transfer date", cls["transfer_date"] or "—")
                    col3.metric("Transfer type", cls["transfer_type"] or "—")
                    col4.metric("Has lien", "Yes" if cls["has_lien"] else "No")

                    st.markdown("---")

                    # Event timeline
                    st.subheader("📅 Event Timeline")
                    timeline = get_property_timeline(conn, prop["id"])
                    if timeline:
                        for event in timeline:
                            with st.container():
                                date_str = event["date"] if event["date"] else "(undated)"
                                st.markdown(f"**{date_str}** — {event['type']}")
                                st.markdown(f"  {event['description']}")
                                st.caption(f"  Source: {event['source_type']}")
                                st.markdown("")
                    else:
                        st.info("No events recorded for this property.")

                    # Evidence
                    st.markdown("---")
                    st.subheader("📎 Evidence & Source Documents")
                    evidence = get_evidence_for_property(conn, prop["id"])
                    if evidence:
                        for ev in evidence:
                            st.markdown(
                                f"- **{ev['source_type']}** ({ev['event_date'] or 'undated'}): "
                                f"{ev['description'] or ''}"
                            )
                            if ev["source_url"]:
                                st.markdown(f"  🔗 [Source]({ev['source_url']})")
                            if ev["document_path"]:
                                st.markdown(f"  📄 `{ev['document_path']}`")
                    else:
                        st.info("No source documents linked yet.")

                    # Missing evidence
                    st.markdown("---")
                    st.subheader("⚠️ Missing Evidence")
                    missing = []
                    if not timeline or not any(e["type"].startswith("Notice") for e in timeline):
                        missing.append("Code-enforcement notice document")
                    if not any(e["type"].startswith("Lien") for e in timeline) and cls["has_lien"]:
                        missing.append("Lien recording document")
                    if not any(e["type"].startswith("Transfer") for e in timeline):
                        missing.append("Deed / transfer document")
                    if missing:
                        for m in missing:
                            st.warning(f"  • {m}")
                    else:
                        st.success("All expected evidence categories are present.")


# ── Screen 4: Export ─────────────────────────────────────────────────────────

elif screen == "Export":
    st.title("📤 Export")

    results = get_all_classifications()

    if not results:
        st.info("No data to export.")
    else:
        col1, col2, col3 = st.columns(3)

        # CSV export
        with col1:
            st.subheader("CSV Property List")
            df = pd.DataFrame(results)
            df["classification_label"] = df["classification"].map(CLASSIFICATION_LABELS)
            display_cols = [
                "apn", "address", "city", "first_notice_date",
                "transfer_date", "transfer_type", "classification_label", "reasoning",
            ]
            available_cols = [c for c in display_cols if c in df.columns]
            csv_export = df[available_cols].copy()
            for column in csv_export.columns:
                csv_export[column] = csv_export[column].map(safe_csv_cell)
            csv_data = csv_export.to_csv(index=False)
            st.download_button(
                "⬇️ Download CSV",
                data=csv_data,
                file_name=f"codesale_properties_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
            )

        # Evidence report
        with col2:
            st.subheader("Evidence Report")
            selected_apn = st.selectbox(
                "Select property",
                options=[r["apn"] for r in results],
                key="export_property",
            )
            if selected_apn:
                with get_connection(db_path) as conn:
                    prop = conn.execute(
                        "SELECT * FROM properties WHERE apn = ?", (selected_apn,)
                    ).fetchone()
                    timeline = get_property_timeline(conn, prop["id"])
                    evidence = get_evidence_for_property(conn, prop["id"])
                    cls = classify_property(prop["id"], conn)

                report_lines = [
                    f"CodeSale Finder — Evidence Report",
                    f"{'=' * 60}",
                    f"APN: {prop['apn']}",
                    f"Address: {prop['address'] or '—'}",
                    f"Classification: {CLASSIFICATION_LABELS.get(cls['classification'], cls['classification'])}",
                    f"Reasoning: {cls['reasoning']}",
                    "",
                    f"Event Timeline:",
                    f"{'-' * 40}",
                ]
                for e in timeline:
                    report_lines.append(f"  {e['date'] or '(undated)'} — {e['type']}")
                    report_lines.append(f"    {e['description']}")
                    report_lines.append(f"    Source: {e['source_type']}")
                    report_lines.append("")

                report_lines.extend([
                    f"Evidence Documents:",
                    f"{'-' * 40}",
                ])
                for ev in evidence:
                    report_lines.append(f"  [{ev['source_type']}] {ev['description'] or ''}")
                    if ev["source_url"]:
                        report_lines.append(f"    URL: {ev['source_url']}")
                    if ev["document_path"]:
                        report_lines.append(f"    File: {ev['document_path']}")
                    report_lines.append("")

                report_text = "\n".join(report_lines)
                st.download_button(
                    "⬇️ Download Report",
                    data=report_text,
                    file_name=f"evidence_{selected_apn}_{datetime.now().strftime('%Y%m%d')}.txt",
                    mime="text/plain",
                )

        # SQLite backup
        with col3:
            st.subheader("SQLite Backup")
            backup_path = Path("data") / f"codesale_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(db_path, backup_path)
            with open(backup_path, "rb") as f:
                st.download_button(
                    "⬇️ Download SQLite DB",
                    data=f.read(),
                    file_name=backup_path.name,
                    mime="application/octet-stream",
                )
            backup_path.unlink()  # clean up temp file
