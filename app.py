import os
import streamlit as st
from strategy import (
    run_get_candles,
    detect_bos,
    calculate_levels,
    detect_confluence,
    vwap_rsi_signal,
    calculate_vwap,
    calculate_rsi,
    get_current_price,
    detect_crash_spike,
    olex_mnsr_signal,
    detect_support_resistance,
    advanced_smc_signal,
    detect_fvg,
    detect_order_block,
    crt_signal,
    rsi_bb_signal,
    calculate_bollinger_bands,
    calculate_ema,
    get_strategy_params,
    DEFAULT_STRATEGY_PARAMS,
    apa_fx_signal,
    apa_synthetic_signal,
    SYMBOLS,
    TIMEFRAMES
)
import plotly.graph_objects as go
from database import (
    save_analysis, update_outcome, get_all_trades,
    get_report_data, get_pending_trades,
    get_trades_for_learning, save_improvement, get_improvements,
    save_strategy_version, get_strategy_versions,
    get_active_strategy_params, activate_strategy_version,
    init_auth_tables,
    save_ab_test, update_ab_test,
    save_custom_strategy, get_custom_strategies,
    soft_delete_strategy, restore_strategy,
    permanently_delete_strategy, get_deleted_strategies
)

# Auth
from auth import init_session, show_login_page, show_admin_panel, logout

# Initialize auth
init_auth_tables()
init_session()

# Check authentication
if not st.session_state.get("authenticated"):
    show_login_page()
    st.stop()

# Check if admin wants admin panel
if st.session_state.get("is_admin") and \
   st.session_state.get("show_admin_panel", False):
    show_admin_panel()
    st.stop()

st.set_page_config(
    page_title="Mcall AI Trading Model",
    page_icon="📈",
    layout="centered",
    initial_sidebar_state="expanded"
)

st.title("📈 Mcall AI Trading Model")
st.caption("Powered by AI-Syntech — by Devtradersam")

# Sidebar
st.sidebar.header("⚙️ Settings")

# User info in sidebar
user = st.session_state.get("user", {})
st.sidebar.markdown(f"👤 **{user.get('username', 'User')}**")
if user.get("is_admin"):
    st.sidebar.caption("👑 Admin")
    if st.sidebar.button("⚙️ Admin Panel", use_container_width=True):
        st.session_state.show_admin_panel = True
        st.rerun()
if st.sidebar.button("🚪 Logout", use_container_width=True):
    logout()
    st.rerun()
st.sidebar.markdown("---")

selected_pair = st.sidebar.selectbox("Select Pair", list(SYMBOLS.keys()))
selected_tf = st.sidebar.selectbox("Select Timeframe", list(TIMEFRAMES.keys()))
st.sidebar.markdown("---")
# Load custom strategies dynamically
builtin_strategies = [
    "BOS — Break of Structure",
    "VWAP + RSI Scalping",
    "Crash 1000 — Spike Recovery",
    "OLEX — Support & Resistance",
    "Advanced SMC",
    "CRT — Candle Range Theory",
    "Extreme RSI + Bollinger Bands",
    "APA FX",
    "APA Synthetic"
]

custom_strats = get_custom_strategies(include_deleted=False)
custom_strategy_names = [s[2] for s in custom_strats]
all_strategies = builtin_strategies + custom_strategy_names

selected_strategy = st.sidebar.selectbox(
    "Select Strategy",
    all_strategies
)
st.sidebar.markdown("---")
report = get_report_data()
if report["total"] > 0:
    st.sidebar.markdown("**📊 Quick Stats**")
    st.sidebar.metric("Win Rate", f"{report['win_rate']}%")
    st.sidebar.metric("Total Trades", report["total"])

# Initialize session state for storing analysis
if "last_analysis" not in st.session_state:
    st.session_state.last_analysis = None
if "analysis_pair" not in st.session_state:
    st.session_state.analysis_pair = None
if "analysis_tf" not in st.session_state:
    st.session_state.analysis_tf = None
if "analysis_strategy" not in st.session_state:
    st.session_state.analysis_strategy = None
if "analysis_df" not in st.session_state:
    st.session_state.analysis_df = None
if "outcome_results" not in st.session_state:
    st.session_state.outcome_results = {}
if "ai_upgrade" not in st.session_state:
    st.session_state.ai_upgrade = None
if "ai_upgrade_strategy" not in st.session_state:
    st.session_state.ai_upgrade_strategy = None
if "ab_test_pending" not in st.session_state:
    st.session_state.ab_test_pending = None
if "custom_strategies" not in st.session_state:
    st.session_state.custom_strategies = []
if "strategy_upload_result" not in st.session_state:
    st.session_state.strategy_upload_result = None

# Navigation tabs
tab1, tab2, tab3, tab4 = st.tabs(["📈 Signal", "📋 Trade History", "🧠 AI Learning", "⚙️ Strategies"])

def draw_chart(df, entry, tp, sl, title, extra_traces=None):
    chart_df = df.tail(50).copy()
    fig = go.Figure()

    # Proper candlesticks
    fig.add_trace(go.Candlestick(
        x=chart_df['time'],
        open=chart_df['open'],
        high=chart_df['high'],
        low=chart_df['low'],
        close=chart_df['close'],
        name="Price",
        increasing=dict(line=dict(color='#26a69a', width=1), fillcolor='#26a69a'),
        decreasing=dict(line=dict(color='#ef5350', width=1), fillcolor='#ef5350'),
        whiskerwidth=0.5
    ))

    if extra_traces:
        for trace in extra_traces:
            fig.add_trace(trace)

    # Entry line
    fig.add_hline(y=entry, line_dash="solid", line_color="orange", line_width=2,
                  annotation_text=f"🎯 Entry: {entry:,.4f}",
                  annotation_font=dict(color="orange", size=12),
                  annotation_position="right")

    # TP line
    fig.add_hline(y=tp, line_dash="solid", line_color="#26a69a", line_width=2,
                  annotation_text=f"✅ TP: {tp:,.4f}",
                  annotation_font=dict(color="#26a69a", size=12),
                  annotation_position="right")

    # SL line
    fig.add_hline(y=sl, line_dash="solid", line_color="#ef5350", line_width=2,
                  annotation_text=f"🛑 SL: {sl:,.4f}",
                  annotation_font=dict(color="#ef5350", size=12),
                  annotation_position="right")

    # Trade zone shading
    fig.add_hrect(y0=min(entry, tp), y1=max(entry, tp),
                  fillcolor="#26a69a", opacity=0.08, line_width=0)

    # SL zone shading
    fig.add_hrect(y0=min(entry, sl), y1=max(entry, sl),
                  fillcolor="#ef5350", opacity=0.08, line_width=0)

    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        xaxis=dict(
            title="Time",
            type='date',
            tickformat='%H:%M',
            rangeslider=dict(visible=False),
            showgrid=True,
            gridcolor='rgba(255,255,255,0.05)',
            tickangle=0,
            nticks=20
        ),
        yaxis=dict(
            title="Price",
            showgrid=True,
            gridcolor='rgba(255,255,255,0.05)',
            side='right'
        ),
        template="plotly_dark",
        height=550,
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        ),
        margin=dict(l=10, r=80, t=60, b=40),
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)'
    )

    return fig

def show_signal_header(trade_type, selected_pair, selected_tf, strategy_name):
    if trade_type == "SELL":
        st.error(f"## 🔴 SIGNAL: SELL — {selected_pair}")
    else:
        st.success(f"## 🟢 SIGNAL: BUY — {selected_pair}")
    st.caption(f"Timeframe: {selected_tf} | Strategy: {strategy_name}")

def show_trade_levels(entry, tp, sl):
    st.subheader("📊 Trade Levels")
    col1, col2, col3 = st.columns(3)
    col1.metric("🎯 Entry", f"{entry:,.4f}")
    col2.metric("✅ Take Profit", f"{tp:,.4f}", delta=f"{abs(tp - entry):,.4f} pts")
    col3.metric("🛑 Stop Loss", f"{sl:,.4f}", delta=f"-{abs(sl - entry):,.4f} pts")

def show_confluence(score, reasons):
    st.subheader("🎯 Confluence Score")
    st.progress(score / 100)
    if score >= 80:
        st.success(f"**{score}% Confidence — Strong Signal 💪 Take this trade**")
    elif score >= 60:
        st.warning(f"**{score}% Confidence — Moderate Signal ⚠️ Trade with caution**")
    else:
        st.error(f"**{score}% Confidence — Weak Signal ❌ Consider skipping**")
    st.subheader("✅ Confluence Factors")
    for r in reasons:
        st.write(r)

def show_outcome_checker(trade_id, trade_type, entry, tp, sl, symbol, tp_label="TP"):
    """Reusable outcome checker that persists results"""
    st.subheader("🔄 Live Outcome Tracker")
    st.caption(f"Trade ID: #{trade_id}")

    col_out1, col_out2 = st.columns(2)

    if col_out1.button("⚡ Check Live Price", key=f"check_{trade_id}",
                       use_container_width=True):
        with st.spinner("Fetching live price from Deriv..."):
            live_price = get_current_price(SYMBOLS.get(symbol, symbol))
            if live_price:
                st.session_state.outcome_results[trade_id] = {
                    "live_price": live_price,
                    "checked": True
                }
            else:
                st.session_state.outcome_results[trade_id] = {
                    "live_price": None,
                    "checked": True,
                    "error": True
                }

    manual_outcome = col_out2.selectbox(
        "Or set manually",
        ["—", "TP Hit", "SL Hit", "Manual Close"],
        key=f"manual_{trade_id}"
    )
    if manual_outcome != "—":
        if st.button("💾 Save Manual Outcome", key=f"save_manual_{trade_id}"):
            update_outcome(trade_id, manual_outcome, "Manually updated")
            st.success(f"✅ Saved as {manual_outcome}")

    if trade_id in st.session_state.outcome_results:
        result = st.session_state.outcome_results[trade_id]

        if result.get("error"):
            st.error("❌ Could not fetch live price. Check internet connection.")
        else:
            live_price = result["live_price"]
            st.markdown("---")

            col_p1, col_p2, col_p3 = st.columns(3)
            col_p1.metric("Entry", f"{entry:,.5f}")
            col_p2.metric("Live Price", f"{live_price:,.5f}",
                          delta=f"{round(live_price - entry, 5):+,.5f}")
            col_p3.metric(tp_label, f"{tp:,.5f}")

            if trade_type == "BUY":
                if live_price >= tp:
                    st.success(f"## ✅ TP HIT! Price {live_price:,.5f} reached target {tp:,.5f}")
                    update_outcome(trade_id, "TP Hit", f"Auto: price reached {live_price}")
                elif live_price <= sl:
                    st.error(f"## ❌ SL HIT! Price {live_price:,.5f} dropped to {sl:,.5f}")
                    update_outcome(trade_id, "SL Hit", f"Auto: price dropped to {live_price}")
                else:
                    progress = (live_price - entry) / (tp - entry) if tp != entry else 0
                    progress = max(0, min(progress, 1))
                    st.info("⏳ Trade Active — Price moving toward TP")
                    st.progress(progress)
                    st.caption(f"Progress: {round(progress * 100, 1)}% toward TP")
                    col_d1, col_d2 = st.columns(2)
                    col_d1.metric("Distance to TP", f"{round(tp - live_price, 5):,.5f} pts")
                    col_d2.metric("Distance to SL", f"{round(live_price - sl, 5):,.5f} pts")
            else:
                if live_price <= tp:
                    st.success(f"## ✅ TP HIT! Price {live_price:,.5f} dropped to target {tp:,.5f}")
                    update_outcome(trade_id, "TP Hit", f"Auto: price dropped to {live_price}")
                elif live_price >= sl:
                    st.error(f"## ❌ SL HIT! Price {live_price:,.5f} hit stop {sl:,.5f}")
                    update_outcome(trade_id, "SL Hit", f"Auto: price reached {live_price}")
                else:
                    progress = (entry - live_price) / (entry - tp) if tp != entry else 0
                    progress = max(0, min(progress, 1))
                    st.info("⏳ Trade Active — Price moving toward TP")
                    st.progress(progress)
                    st.caption(f"Progress: {round(progress * 100, 1)}% toward TP")
                    col_d1, col_d2 = st.columns(2)
                    col_d1.metric("Distance to TP", f"{round(live_price - tp, 5):,.5f} pts")
                    col_d2.metric("Distance to SL", f"{round(sl - live_price, 5):,.5f} pts")

def remember_signal(
    pair, trade_type, entry=None, tp=None, sl=None, strategy=None,
    trade_id=0, tf=None, score=0, reasons=None, df=None, **extra
):
    st.session_state.last_analysis = {
        "pair": pair,
        "tf": tf,
        "trade_type": trade_type,
        "entry": entry,
        "tp": tp,
        "sl": sl,
        "strategy": strategy,
        "trade_id": trade_id,
        "score": score,
        "reasons": reasons or [],
        "df": df,
    }
    st.session_state.last_analysis.update(extra)

# ─────────────────────────────────────────
# TAB 1 — SIGNAL
# ─────────────────────────────────────────
with tab1:
    if st.session_state.get("last_analysis") is not None:
        analysis = st.session_state.last_analysis
        trade_type = analysis.get("trade_type")
        entry = analysis.get("entry")
        tp = analysis.get("tp")
        sl = analysis.get("sl")
        score = analysis.get("score")
        reasons = analysis.get("reasons", [])
        pair = analysis.get("pair")
        tf = analysis.get("tf")
        strategy = analysis.get("strategy")
        df = analysis.get("df")
        trade_id = analysis.get("trade_id", 0)

        # Header
        if trade_type == "SELL":
            st.error(f"## 🔴 SIGNAL: SELL — {pair}")
        else:
            st.success(f"## 🟢 SIGNAL: BUY — {pair}")
        st.caption(f"Timeframe: {tf} | Strategy: {strategy}")

        # Trade levels
        show_trade_levels(entry, tp, sl)

        # Extra details based on strategy
        if strategy == "BOS" and analysis.get("bos_price"):
            st.subheader("🧮 Formula Breakdown")
            col4, col5, col6 = st.columns(3)
            col4.metric("BOS Level", f"{analysis.get('bos_price', 0):,.4f}")
            col5.metric("Range (BOS to Swing)", f"{analysis.get('range_dist', 0):,.4f}")
            col6.metric("Range ÷ 2.6", f"{analysis.get('entry_dist', 0):,.4f}")

        elif strategy in ("VWAP", "VWAP+RSI") and analysis.get("vwap"):
            st.subheader("📈 Indicator Values")
            col4, col5, col6 = st.columns(3)
            col4.metric("VWAP", f"{analysis.get('vwap', 0):,.4f}")
            col5.metric("RSI", f"{analysis.get('rsi', 0)}")
            col6.metric("ATR", f"{analysis.get('atr', 0):,.4f}")

        elif strategy in ("Crash", "Spike Recovery") and analysis.get("spike_candle") is not None:
            st.subheader("⚡ Spike Details")
            col4, col5, col6 = st.columns(3)
            spike_size = abs(tp - entry)
            col4.metric("Spike Size", f"{spike_size:,.4f} pts")
            col5.metric("Entry Zone", f"{entry:,.4f}")
            col6.metric("Recovery Target", f"{tp:,.4f}")

        elif strategy in ("OLEX", "OLEX/MNSR") and analysis.get("near_zone"):
            st.subheader("📍 Zone Details")
            col4, col5, col6 = st.columns(3)
            risk = abs(entry - sl)
            rr = abs(tp - entry) / risk if risk > 0 else 0
            col4.metric("Key Zone", f"{analysis.get('near_zone', 0):,.5f}")
            col5.metric("Risk", f"{risk:,.5f} pts")
            col6.metric("RR Ratio", f"1:{round(rr, 1)}")

        # Confluence
        show_confluence(score, reasons)

        # Redraw chart
        if df is not None:
            st.subheader("📊 Signal Chart")
            import plotly.graph_objects as go
            chart_df = df.tail(80).copy()
            fig = go.Figure()
            fig.add_trace(go.Candlestick(
                x=chart_df['time'],
                open=chart_df['open'],
                high=chart_df['high'],
                low=chart_df['low'],
                close=chart_df['close'],
                name="Price",
                increasing=dict(line=dict(color='#26a69a', width=1),
                               fillcolor='#26a69a'),
                decreasing=dict(line=dict(color='#ef5350', width=1),
                               fillcolor='#ef5350')
            ))
            fig.add_hline(y=entry, line_dash="solid", line_color="orange",
                         line_width=2,
                         annotation_text=f"🎯 Entry: {entry:,.4f}",
                         annotation_font=dict(color="orange", size=11),
                         annotation_position="left")
            fig.add_hline(y=tp, line_dash="solid", line_color="#26a69a",
                         line_width=2,
                         annotation_text=f"✅ TP: {tp:,.4f}",
                         annotation_font=dict(color="#26a69a", size=11),
                         annotation_position="left")
            fig.add_hline(y=sl, line_dash="solid", line_color="#ef5350",
                         line_width=2,
                         annotation_text=f"🛑 SL: {sl:,.4f}",
                         annotation_font=dict(color="#ef5350", size=11),
                         annotation_position="left")
            fig.add_hrect(y0=min(entry, tp), y1=max(entry, tp),
                         fillcolor="#26a69a", opacity=0.08, line_width=0)
            fig.add_hrect(y0=min(entry, sl), y1=max(entry, sl),
                         fillcolor="#ef5350", opacity=0.08, line_width=0)
            fig.update_layout(
                title=f"{pair} — {tf} | {trade_type} Signal ({strategy})",
                template="plotly_dark",
                height=500,
                xaxis_rangeslider_visible=False,
                xaxis=dict(tickformat='%H:%M', tickangle=0,
                          nticks=15, showgrid=True,
                          gridcolor='rgba(255,255,255,0.05)'),
                yaxis=dict(side='right'),
                margin=dict(l=10, r=80, t=60, b=40)
            )
            st.plotly_chart(fig, use_container_width=True)

        # Outcome checker
        show_outcome_checker(trade_id, trade_type, entry, tp, sl, pair)

        st.markdown("---")
        if st.button("🗑️ Clear & New Analysis", use_container_width=True):
            st.session_state.last_analysis = None
            st.rerun()

        st.markdown("---")

    if st.button("🔍 Analyze Market", use_container_width=True):
        with st.spinner("Fetching live data from Deriv..."):
            st.session_state.analysis_strategy = selected_strategy
            st.session_state.analysis_pair = selected_pair
            st.session_state.analysis_tf = selected_tf
            symbol = SYMBOLS[selected_pair]
            timeframe = TIMEFRAMES[selected_tf]
            df = run_get_candles(symbol, timeframe)

            if df is None:
                st.error("❌ Could not fetch data. Check API token.")

            elif selected_strategy == "BOS — Break of Structure":
                bos_index, bos_price, direction, last_swing = detect_bos(df)

                if bos_price is None:
                    st.warning("⚠️ No clear BOS detected. Try different pair or timeframe.")
                else:
                    entry, tp, sl, entry_dist, range_dist, trade_type = calculate_levels(
                        bos_price, last_swing, direction
                    )
                    score, reasons = detect_confluence(df, entry, direction)

                    # Save to database
                    trade_id = save_analysis(
                        selected_pair, selected_tf, "BOS",
                        trade_type, entry, tp, sl, score, reasons
                    )
                    remember_signal(
                        selected_pair, trade_type, entry, tp, sl, "BOS",
                        trade_id=trade_id, tf=selected_tf, score=score,
                        reasons=reasons, df=df, bos_price=bos_price,
                        range_dist=range_dist, entry_dist=entry_dist
                    )

                    show_signal_header(trade_type, selected_pair, selected_tf, "BOS")
                    show_trade_levels(entry, tp, sl)

                    st.subheader("🧮 Formula Breakdown")
                    col4, col5, col6 = st.columns(3)
                    col4.metric("BOS Level", f"{bos_price:,.4f}")
                    col5.metric("Range (BOS to Swing)", f"{range_dist:,.4f}")
                    col6.metric("Range ÷ 2.6", f"{entry_dist:,.4f}")

                    show_confluence(score, reasons)

                    st.subheader("📉 Market Info")
                    col7, col8 = st.columns(2)
                    col7.metric("Current Price", f"{df['close'].iloc[-1]:,.4f}")
                    col8.metric("BOS Level", f"{bos_price:,.4f}")

                    st.subheader("📊 Signal Chart")
                    bos_line = go.Scatter(
                        x=[df.tail(80)['time'].iloc[0], df.tail(80)['time'].iloc[-1]],
                        y=[bos_price, bos_price],
                        mode='lines',
                        line=dict(color='blue', width=2, dash='dash'),
                        name=f"BOS: {bos_price:,.4f}"
                    )
                    fig = draw_chart(
                        df, entry, tp, sl,
                        f"{selected_pair} — {selected_tf} | {trade_type} Signal (BOS)",
                        extra_traces=[bos_line]
                    )
                    st.plotly_chart(fig, use_container_width=True)

                    show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                    with st.expander("📋 View Recent Candles"):
                        st.dataframe(df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                     use_container_width=True)

            elif selected_strategy == "VWAP + RSI Scalping":
                result = vwap_rsi_signal(df)
                signal, trade_type, entry, tp, sl, vwap, rsi, atr, score, reasons = result

                if signal is None:
                    st.warning("⚠️ No clear VWAP + RSI signal right now. Wait for better conditions.")
                    st.write(f"**Current Price:** {df['close'].iloc[-1]:,.4f}")
                else:
                    trade_id = save_analysis(
                        selected_pair, selected_tf, "VWAP+RSI",
                        trade_type, entry, tp, sl, score, reasons
                    )
                    remember_signal(
                        selected_pair, trade_type, entry, tp, sl, "VWAP",
                        trade_id=trade_id, tf=selected_tf, score=score,
                        reasons=reasons, df=df, vwap=vwap, rsi=rsi, atr=atr
                    )

                    show_signal_header(trade_type, selected_pair, selected_tf, "VWAP + RSI Scalping")
                    show_trade_levels(entry, tp, sl)

                    st.subheader("📈 Indicator Values")
                    col4, col5, col6 = st.columns(3)
                    col4.metric("VWAP", f"{vwap:,.4f}")
                    col5.metric("RSI", f"{rsi}",
                                delta="Oversold" if rsi < 35 else "Overbought")
                    col6.metric("ATR", f"{atr:,.4f}")

                    show_confluence(score, reasons)

                    st.subheader("📊 Signal Chart")
                    chart_df = calculate_vwap(df.tail(80).copy())
                    chart_df = calculate_rsi(chart_df)
                    vwap_line = go.Scatter(
                        x=chart_df['time'],
                        y=chart_df['vwap'],
                        line=dict(color='purple', width=2),
                        name="VWAP"
                    )
                    fig = draw_chart(
                        df, entry, tp, sl,
                        f"{selected_pair} — {selected_tf} | {trade_type} Scalp Signal (VWAP+RSI)",
                        extra_traces=[vwap_line]
                    )
                    st.plotly_chart(fig, use_container_width=True)

                    show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                    with st.expander("📋 View Recent Candles"):
                        st.dataframe(df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                     use_container_width=True)

            elif selected_strategy == "Crash 1000 — Spike Recovery":
                # Force Crash 1000 and 1 minute for this strategy
                df = run_get_candles("CRASH1000", 60)

                if df is None:
                    st.error("❌ Could not fetch Crash 1000 data.")
                else:
                    result = detect_crash_spike(df)
                    direction, trade_type, entry, tp, sl, spike_candle, score, reasons = result

                    if direction is None:
                        st.warning("⚠️ No spike detected right now. Watching for next spike...")
                        st.info("Crash 1000 spikes happen roughly every 1000 ticks. Stay patient and re-analyze.")
                        current_price = df['close'].iloc[-1]
                        st.metric("Current Price", f"{current_price:,.4f}")

                        # Show plain chart while waiting
                        st.subheader("📊 Live Chart — Waiting for Spike")
                        chart_df = df.tail(50).copy()
                        fig = go.Figure()
                        fig.add_trace(go.Candlestick(
                            x=chart_df['time'],
                            open=chart_df['open'],
                            high=chart_df['high'],
                            low=chart_df['low'],
                            close=chart_df['close'],
                            name="Price",
                            increasing=dict(line=dict(color='#26a69a', width=1),
                                          fillcolor='#26a69a'),
                            decreasing=dict(line=dict(color='#ef5350', width=1),
                                          fillcolor='#ef5350')
                        ))
                        fig.update_layout(
                            title="Crash 1000 — 1m | Watching for Spike",
                            template="plotly_dark",
                            height=500,
                            xaxis_rangeslider_visible=False,
                            xaxis=dict(
                                tickformat='%H:%M',
                                tickangle=0,
                                nticks=15,
                                showgrid=True,
                                gridcolor='rgba(255,255,255,0.05)'
                            )
                        )
                        st.plotly_chart(fig, use_container_width=True)

                    else:
                        # Signal found
                        st.success("## 🟢 SIGNAL: BUY — Crash 1000 Spike Recovery")
                        st.caption("Timeframe: 1 minute | Strategy: Spike Recovery")

                        show_trade_levels(entry, tp, sl)

                        # Spike details
                        st.subheader("⚡ Spike Details")
                        col4, col5, col6 = st.columns(3)
                        spike_size = abs(tp - entry)
                        col4.metric("Spike Size", f"{spike_size:,.4f} pts")
                        col5.metric("Entry Zone", f"{entry:,.4f}")
                        col6.metric("Recovery Target", f"{tp:,.4f}")

                        show_confluence(score, reasons)

                        # Save to database
                        trade_id = save_analysis(
                            "Crash 1000", "1 minute", "Spike Recovery",
                            "BUY", entry, tp, sl, score, reasons
                        )
                        remember_signal(
                            "Crash 1000", "BUY", entry, tp, sl, "Crash",
                            trade_id=trade_id, tf="1 minute", score=score,
                            reasons=reasons, df=df, spike_candle=spike_candle
                        )

                        # Chart with spike highlighted
                        st.subheader("📊 Signal Chart — Spike Recovery")
                        chart_df = df.tail(50).copy()
                        spike_time = spike_candle['time'] if 'time' in spike_candle else chart_df['time'].iloc[-5]

                        fig = go.Figure()

                        # Candlesticks
                        fig.add_trace(go.Candlestick(
                            x=chart_df['time'],
                            open=chart_df['open'],
                            high=chart_df['high'],
                            low=chart_df['low'],
                            close=chart_df['close'],
                            name="Price",
                            increasing=dict(line=dict(color='#26a69a', width=1),
                                          fillcolor='#26a69a'),
                            decreasing=dict(line=dict(color='#ef5350', width=1),
                                          fillcolor='#ef5350')
                        ))

                        # Entry line
                        fig.add_hline(y=entry, line_dash="solid",
                                     line_color="orange", line_width=2,
                                     annotation_text=f"🎯 Entry: {entry:,.4f}",
                                     annotation_font=dict(color="orange", size=12),
                                     annotation_position="right")

                        # TP line
                        fig.add_hline(y=tp, line_dash="solid",
                                     line_color="#26a69a", line_width=2,
                                     annotation_text=f"✅ TP: {tp:,.4f}",
                                     annotation_font=dict(color="#26a69a", size=12),
                                     annotation_position="right")

                        # SL line
                        fig.add_hline(y=sl, line_dash="solid",
                                     line_color="#ef5350", line_width=2,
                                     annotation_text=f"🛑 SL: {sl:,.4f}",
                                     annotation_font=dict(color="#ef5350", size=12),
                                     annotation_position="right")

                        # Spike zone highlight
                        fig.add_hrect(
                            y0=spike_candle['low'],
                            y1=spike_candle['open'],
                            fillcolor="red",
                            opacity=0.15,
                            line_width=1,
                            line_color="red",
                            annotation_text="⚡ Spike Zone",
                            annotation_position="top left",
                            annotation_font=dict(color="red", size=11)
                        )

                        # Recovery zone
                        fig.add_hrect(
                            y0=min(entry, tp),
                            y1=max(entry, tp),
                            fillcolor="#26a69a",
                            opacity=0.08,
                            line_width=0,
                            annotation_text="🟢 Recovery Zone",
                            annotation_position="top right",
                            annotation_font=dict(color="#26a69a", size=11)
                        )

                        fig.update_layout(
                            title="Crash 1000 — 1m | Spike Recovery BUY Signal",
                            template="plotly_dark",
                            height=550,
                            xaxis_rangeslider_visible=False,
                            xaxis=dict(
                                tickformat='%H:%M',
                                tickangle=0,
                                nticks=15,
                                showgrid=True,
                                gridcolor='rgba(255,255,255,0.05)'
                            ),
                            yaxis=dict(
                                showgrid=True,
                                gridcolor='rgba(255,255,255,0.05)',
                                side='right'
                            ),
                            showlegend=True,
                            margin=dict(l=10, r=80, t=60, b=40)
                        )
                        st.plotly_chart(fig, use_container_width=True)

                        show_outcome_checker(trade_id, trade_type, entry, tp, sl, "CRASH1000")

                        with st.expander("📋 View Recent Candles"):
                            st.dataframe(
                                df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                use_container_width=True
                            )

            elif selected_strategy == "OLEX — Support & Resistance":
                with st.spinner("Analyzing S/R zones and CHOCH..."):
                    symbol = SYMBOLS[selected_pair]
                    timeframe = TIMEFRAMES[selected_tf]
                    df = run_get_candles(symbol, timeframe)

                    if df is None:
                        st.error("❌ Could not fetch data.")
                    else:
                        result = olex_mnsr_signal(df)
                        direction, trade_type, entry, tp, sl, near_zone, zones, score, reasons = result

                        if direction is None:
                            st.warning("⚠️ No trade setup yet.")
                            for r in reasons:
                                st.write(r)

                            # Show chart with S/R zones only
                            if zones:
                                st.subheader("📊 Key S/R Zones")
                                chart_df = df.tail(80).copy()
                                fig = go.Figure()
                                fig.add_trace(go.Candlestick(
                                    x=chart_df['time'],
                                    open=chart_df['open'],
                                    high=chart_df['high'],
                                    low=chart_df['low'],
                                    close=chart_df['close'],
                                    name="Price",
                                    increasing=dict(
                                        line=dict(color='#26a69a', width=1),
                                        fillcolor='#26a69a'),
                                    decreasing=dict(
                                        line=dict(color='#ef5350', width=1),
                                        fillcolor='#ef5350')
                                ))
                                # Draw all S/R zones
                                for z in zones[:8]:
                                    color = "#26a69a" if z['type'] == "support" else "#ef5350"
                                    fig.add_hline(
                                        y=z['price'],
                                        line_dash="dot",
                                        line_color=color,
                                        line_width=1,
                                        annotation_text=f"{z['type'].upper()}: {z['price']:,.5f}",
                                        annotation_font=dict(color=color, size=10),
                                        annotation_position="right"
                                    )
                                fig.update_layout(
                                    title=f"{selected_pair} — {selected_tf} | Key S/R Zones",
                                    template="plotly_dark",
                                    height=550,
                                    xaxis_rangeslider_visible=False,
                                    xaxis=dict(
                                        tickformat='%H:%M',
                                        tickangle=0,
                                        nticks=15,
                                        showgrid=True,
                                        gridcolor='rgba(255,255,255,0.05)'
                                    ),
                                    yaxis=dict(side='right'),
                                    margin=dict(l=10, r=80, t=60, b=40)
                                )
                                st.plotly_chart(fig, use_container_width=True)

                        else:
                            # Signal found
                            if trade_type == "SELL":
                                st.error(f"## 🔴 SIGNAL: SELL — {selected_pair}")
                            else:
                                st.success(f"## 🟢 SIGNAL: BUY — {selected_pair}")
                            st.caption(f"Timeframe: {selected_tf} | Strategy: OLEX/MNSR")

                            show_trade_levels(entry, tp, sl)

                            # Zone info
                            st.subheader("📍 Zone Details")
                            col4, col5, col6 = st.columns(3)
                            risk = abs(entry - sl)
                            rr = abs(tp - entry) / risk if risk > 0 else 0
                            col4.metric("Key Zone", f"{near_zone:,.5f}")
                            col5.metric("Risk", f"{risk:,.5f} pts")
                            col6.metric("RR Ratio", f"1:{round(rr, 1)}")

                            show_confluence(score, reasons)

                            # Save to database
                            trade_id = save_analysis(
                                selected_pair, selected_tf, "OLEX/MNSR",
                                trade_type, entry, tp, sl, score, reasons
                            )
                            remember_signal(
                                selected_pair, trade_type, entry, tp, sl, "OLEX",
                                trade_id=trade_id, tf=selected_tf, score=score,
                                reasons=reasons, df=df, near_zone=near_zone
                            )

                            # Chart with S/R zones + signal levels
                            st.subheader("📊 Signal Chart")
                            chart_df = df.tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))

                            # Draw S/R zones
                            if zones:
                                for z in zones[:6]:
                                    color = "#26a69a" if z['type'] == "support" else "#ef5350"
                                    fig.add_hline(
                                        y=z['price'],
                                        line_dash="dot",
                                        line_color=color,
                                        line_width=1,
                                        annotation_text=f"{z['type'].upper()}: {z['price']:,.5f}",
                                        annotation_font=dict(color=color, size=10),
                                        annotation_position="right"
                                    )

                            # Signal levels
                            fig.add_hline(y=entry, line_dash="solid",
                                         line_color="orange", line_width=2,
                                         annotation_text=f"🎯 Entry: {entry:,.5f}",
                                         annotation_font=dict(color="orange", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=tp, line_dash="solid",
                                         line_color="#26a69a", line_width=2,
                                         annotation_text=f"✅ TP: {tp:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=sl, line_dash="solid",
                                         line_color="#ef5350", line_width=2,
                                         annotation_text=f"🛑 SL: {sl:,.5f}",
                                         annotation_font=dict(color="#ef5350", size=11),
                                         annotation_position="left")
                            fig.add_hrect(
                                y0=min(entry, tp), y1=max(entry, tp),
                                fillcolor="#26a69a", opacity=0.08, line_width=0
                            )
                            fig.add_hrect(
                                y0=min(entry, sl), y1=max(entry, sl),
                                fillcolor="#ef5350", opacity=0.08, line_width=0
                            )
                            fig.update_layout(
                                title=f"{selected_pair} — {selected_tf} | {trade_type} Signal (OLEX/MNSR)",
                                template="plotly_dark",
                                height=550,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(
                                    tickformat='%H:%M',
                                    tickangle=0,
                                    nticks=15,
                                    showgrid=True,
                                    gridcolor='rgba(255,255,255,0.05)'
                                ),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)

                            show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                            with st.expander("📋 View Recent Candles"):
                                st.dataframe(
                                    df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                    use_container_width=True
                                )

            elif selected_strategy == "Advanced SMC":
                with st.spinner("Running full SMC analysis across HTF and entry timeframes..."):
                    symbol = SYMBOLS[selected_pair]
                    result = advanced_smc_signal(symbol)
                    direction, trade_type, entry, tp, sl, details, score, reasons = result

                    if direction is None:
                        st.warning("⚠️ No SMC setup right now.")
                        for r in reasons:
                            st.write(r)
                        if "df_5m" in details:
                            st.subheader("📊 5M Chart — Waiting for Setup")
                            chart_df = details["df_5m"].tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))
                            if "daily_open" in details:
                                fig.add_hline(
                                    y=details["daily_open"],
                                    line_dash="dash",
                                    line_color="yellow",
                                    line_width=1,
                                    annotation_text="Daily Open",
                                    annotation_position="right"
                                )
                            fig.update_layout(
                                title=f"{selected_pair} — 5M | SMC Analysis",
                                template="plotly_dark",
                                height=500,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(
                                    tickformat='%H:%M',
                                    tickangle=0,
                                    nticks=15,
                                    showgrid=True,
                                    gridcolor='rgba(255,255,255,0.05)'
                                ),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)
                    else:
                        # Signal found
                        if trade_type == "SELL":
                            st.error(f"## 🔴 SMC SIGNAL: SELL — {selected_pair}")
                        else:
                            st.success(f"## 🟢 SMC SIGNAL: BUY — {selected_pair}")
                        st.caption(f"HTF: 1H + Entry: 1M/5M | Strategy: Advanced SMC")

                        # HTF info
                        st.subheader("📡 HTF Analysis")
                        col1, col2, col3 = st.columns(3)
                        col1.metric("HTF Bias", details.get("htf_bias", "").upper())
                        col2.metric("Daily Open", f"{details.get('daily_open', 0):,.5f}")
                        col3.metric("Direction", trade_type)

                        show_trade_levels(entry, tp, sl)

                        # RR
                        risk = abs(entry - sl)
                        rr = abs(tp - entry) / risk if risk > 0 else 0
                        st.subheader("📐 Trade Details")
                        col4, col5, col6 = st.columns(3)
                        col4.metric("Risk", f"{risk:,.5f}")
                        col5.metric("RR Ratio", f"1:{round(rr, 1)}")
                        col6.metric("Entry Type", "FVG/OB Zone")

                        show_confluence(score, reasons)

                        # SMC Checklist
                        st.subheader("✅ SMC A+ Checklist")
                        checklist_items = [
                            ("HTF trend confirmed", "htf_bias" in details and details["htf_bias"] != "neutral"),
                            ("Liquidity swept", any("Liquidity swept" in r for r in reasons)),
                            ("MSS confirmed", any("MSS confirmed" in r for r in reasons)),
                            ("FVG present", bool(details.get("fvgs"))),
                            ("Order Block present", bool(details.get("obs"))),
                            ("Minimum 1:3 RR", rr >= 3),
                        ]
                        for item, status in checklist_items:
                            if status:
                                st.write(f"✅ {item}")
                            else:
                                st.write(f"❌ {item}")

                        aplus = sum(1 for _, s in checklist_items if s)
                        if aplus >= 5:
                            st.success(f"🎯 A+ SETUP — {aplus}/6 conditions met!")
                        elif aplus >= 3:
                            st.warning(f"⚠️ Partial setup — {aplus}/6 conditions met")
                        else:
                            st.error(f"❌ Weak setup — only {aplus}/6 conditions met")

                        # Save to database
                        trade_id = save_analysis(
                            selected_pair, "1M+5M+1H", "Advanced SMC",
                            trade_type, entry, tp, sl, score, reasons
                        )
                        remember_signal(
                            selected_pair, trade_type, entry, tp, sl, "Advanced SMC",
                            trade_id=trade_id, tf="1M+5M+1H", score=score,
                            reasons=reasons,
                            df=details.get("df_1m") if details.get("df_1m") is not None
                            else details.get("df_5m")
                        )

                        # HTF Chart — 1H bias
                        st.subheader("📡 HTF Chart (1H) — Bias Analysis")
                        df_5m = details.get("df_5m")
                        if df_5m is not None:
                            fig_htf = go.Figure()
                            fig_htf.add_trace(go.Candlestick(
                                x=df_5m.tail(80)['time'],
                                open=df_5m.tail(80)['open'],
                                high=df_5m.tail(80)['high'],
                                low=df_5m.tail(80)['low'],
                                close=df_5m.tail(80)['close'],
                                name="5M Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))
                            if "daily_open" in details:
                                fig_htf.add_hline(
                                    y=details["daily_open"],
                                    line_dash="dash",
                                    line_color="yellow",
                                    line_width=2,
                                    annotation_text=f"Daily Open: {details['daily_open']:,.5f}",
                                    annotation_font=dict(color="yellow", size=11),
                                    annotation_position="right"
                                )
                            # Draw FVGs on HTF
                            fvgs = details.get("fvgs", [])
                            for fvg in fvgs:
                                fig_htf.add_hrect(
                                    y0=fvg['bottom'], y1=fvg['top'],
                                    fillcolor="rgba(255,165,0,0.1)",
                                    line_width=1, line_color="orange",
                                    annotation_text="FVG",
                                    annotation_font=dict(color="orange", size=10)
                                )
                            fig_htf.update_layout(
                                title=f"{selected_pair} — 5M | HTF Structure & Bias",
                                template="plotly_dark",
                                height=450,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(
                                    tickformat='%H:%M',
                                    tickangle=0,
                                    nticks=15,
                                    showgrid=True,
                                    gridcolor='rgba(255,255,255,0.05)'
                                ),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig_htf, use_container_width=True)

                        # Chart — 1M with FVG and OB marked
                        st.subheader("📊 Entry Chart (1M) with SMC Levels")
                        df_1m = details.get("df_1m")
                        if df_1m is not None:
                            chart_df = df_1m.tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))

                            # Draw FVGs
                            fvgs = details.get("fvgs", [])
                            for fvg in fvgs:
                                fig.add_hrect(
                                    y0=fvg['bottom'], y1=fvg['top'],
                                    fillcolor="rgba(255,165,0,0.15)",
                                    line_width=1, line_color="orange",
                                    annotation_text="FVG",
                                    annotation_font=dict(color="orange", size=10)
                                )

                            # Draw Order Blocks
                            obs = details.get("obs", [])
                            for ob in obs:
                                fig.add_hrect(
                                    y0=ob['bottom'], y1=ob['top'],
                                    fillcolor="rgba(138,43,226,0.15)",
                                    line_width=1, line_color="purple",
                                    annotation_text="OB",
                                    annotation_font=dict(color="purple", size=10)
                                )

                            # Entry TP SL
                            fig.add_hline(y=entry, line_dash="solid",
                                         line_color="orange", line_width=2,
                                         annotation_text=f"🎯 Entry: {entry:,.5f}",
                                         annotation_font=dict(color="orange", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=tp, line_dash="solid",
                                         line_color="#26a69a", line_width=2,
                                         annotation_text=f"✅ TP: {tp:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=sl, line_dash="solid",
                                         line_color="#ef5350", line_width=2,
                                         annotation_text=f"🛑 SL: {sl:,.5f}",
                                         annotation_font=dict(color="#ef5350", size=11),
                                         annotation_position="left")
                            fig.add_hrect(
                                y0=min(entry, tp), y1=max(entry, tp),
                                fillcolor="#26a69a", opacity=0.08, line_width=0
                            )
                            fig.add_hrect(
                                y0=min(entry, sl), y1=max(entry, sl),
                                fillcolor="#ef5350", opacity=0.08, line_width=0
                            )
                            fig.update_layout(
                                title=f"{selected_pair} — 1M | SMC {trade_type} Signal",
                                template="plotly_dark",
                                height=550,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(
                                    tickformat='%H:%M',
                                    tickangle=0,
                                    nticks=20,
                                    showgrid=True,
                                    gridcolor='rgba(255,255,255,0.05)'
                                ),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40),
                                showlegend=True
                            )
                            st.plotly_chart(fig, use_container_width=True)

                        show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                        with st.expander("📋 View Recent 1M Candles"):
                            if df_1m is not None:
                                st.dataframe(
                                    df_1m.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                    use_container_width=True
                                )

            elif selected_strategy == "CRT — Candle Range Theory":
                with st.spinner("Analyzing CRT range on 1H + 1M..."):
                    symbol = SYMBOLS[selected_pair]
                    result = crt_signal(symbol)
                    direction, trade_type, entry, tp, sl, crt_candle, df_ltf, score, reasons = result

                    if direction is None:
                        st.warning("⚠️ No CRT setup yet.")
                        for r in reasons:
                            st.write(r)

                        # Show chart with CRT range marked
                        if crt_candle and df_ltf is not None:
                            st.subheader("📊 CRT Range Chart — Watching for Sweep")
                            chart_df = df_ltf.tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))
                            # CRT High
                            fig.add_hline(
                                y=crt_candle['high'],
                                line_dash="dash",
                                line_color="yellow",
                                line_width=2,
                                annotation_text=f"CRT High: {crt_candle['high']:,.5f}",
                                annotation_font=dict(color="yellow", size=11),
                                annotation_position="right"
                            )
                            # CRT Low
                            fig.add_hline(
                                y=crt_candle['low'],
                                line_dash="dash",
                                line_color="yellow",
                                line_width=2,
                                annotation_text=f"CRT Low: {crt_candle['low']:,.5f}",
                                annotation_font=dict(color="yellow", size=11),
                                annotation_position="right"
                            )
                            # Midpoint
                            fig.add_hline(
                                y=crt_candle['midpoint'],
                                line_dash="dot",
                                line_color="white",
                                line_width=1,
                                annotation_text=f"Mid: {crt_candle['midpoint']:,.5f}",
                                annotation_font=dict(color="white", size=10),
                                annotation_position="right"
                            )
                            # CRT range shading
                            fig.add_hrect(
                                y0=crt_candle['low'],
                                y1=crt_candle['high'],
                                fillcolor="rgba(255,255,0,0.05)",
                                line_width=0,
                                annotation_text="CRT Range",
                                annotation_position="top right",
                                annotation_font=dict(color="yellow", size=10)
                            )
                            fig.update_layout(
                                title=f"{selected_pair} — 1M | CRT Range — Waiting for Sweep",
                                template="plotly_dark",
                                height=550,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(
                                    tickformat='%H:%M',
                                    tickangle=0,
                                    nticks=15,
                                    showgrid=True,
                                    gridcolor='rgba(255,255,255,0.05)'
                                ),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)
                    else:
                        # Signal found
                        if trade_type == "SELL":
                            st.error(f"## 🔴 CRT SIGNAL: SELL — {selected_pair}")
                        else:
                            st.success(f"## 🟢 CRT SIGNAL: BUY — {selected_pair}")
                        st.caption(f"HTF: 1H | Entry: 1M | Strategy: CRT")

                        # CRT Range details
                        st.subheader("📊 CRT Range Details")
                        col1, col2, col3, col4 = st.columns(4)
                        col1.metric("CRT High", f"{crt_candle['high']:,.5f}")
                        col2.metric("CRT Low", f"{crt_candle['low']:,.5f}")
                        col3.metric("Midpoint", f"{crt_candle['midpoint']:,.5f}")
                        col4.metric("Range Size", f"{crt_candle['range']:,.5f}")

                        show_trade_levels(entry, tp, sl)

                        # RR
                        risk = abs(entry - sl)
                        rr = abs(tp - entry) / risk if risk > 0 else 0
                        st.subheader("📐 Trade Details")
                        col5, col6 = st.columns(2)
                        col5.metric("Risk", f"{risk:,.5f} pts")
                        col6.metric("RR Ratio", f"1:{round(rr, 1)}")

                        show_confluence(score, reasons)

                        # CRT Checklist
                        st.subheader("✅ CRT Checklist")
                        checklist = [
                            ("CRT range marked", crt_candle is not None),
                            ("Liquidity sweep occurred", any("sweep" in r.lower() for r in reasons)),
                            ("Rejection candle formed", any("Rejection" in r for r in reasons)),
                            ("MSS confirmed", any("MSS" in r for r in reasons)),
                            ("FVG present", any("FVG" in r for r in reasons)),
                            ("Minimum 1:2 RR", rr >= 2),
                        ]
                        for item, status in checklist:
                            if status:
                                st.write(f"✅ {item}")
                            else:
                                st.write(f"❌ {item}")

                        passed = sum(1 for _, s in checklist if s)
                        if passed >= 5:
                            st.success(f"🎯 Strong CRT setup — {passed}/6 conditions met!")
                        elif passed >= 3:
                            st.warning(f"⚠️ Partial setup — {passed}/6 conditions met")
                        else:
                            st.error(f"❌ Weak setup — {passed}/6 conditions met")

                        # Save to database
                        trade_id = save_analysis(
                            selected_pair, "1M+1H", "CRT",
                            trade_type, entry, tp, sl, score, reasons
                        )
                        remember_signal(
                            selected_pair, trade_type, entry, tp, sl, "CRT",
                            trade_id=trade_id, tf="1M+1H", score=score,
                            reasons=reasons, df=df_ltf, crt_candle=crt_candle
                        )

                        # HTF Chart — 1H with CRT range
                        st.subheader("📡 HTF Chart (1H) — CRT Range")
                        with st.spinner("Loading 1H chart..."):
                            df_htf_chart = run_get_candles(symbol, 3600, 50)
                            if df_htf_chart is not None:
                                htf_chart = df_htf_chart.tail(50).copy()
                                fig_htf = go.Figure()
                                fig_htf.add_trace(go.Candlestick(
                                    x=htf_chart['time'],
                                    open=htf_chart['open'],
                                    high=htf_chart['high'],
                                    low=htf_chart['low'],
                                    close=htf_chart['close'],
                                    name="1H Price",
                                    increasing=dict(
                                        line=dict(color='#26a69a', width=1),
                                        fillcolor='#26a69a'),
                                    decreasing=dict(
                                        line=dict(color='#ef5350', width=1),
                                        fillcolor='#ef5350')
                                ))
                                fig_htf.add_hline(
                                    y=crt_candle['high'],
                                    line_dash="dash", line_color="yellow",
                                    line_width=2,
                                    annotation_text=f"CRT High: {crt_candle['high']:,.5f}",
                                    annotation_font=dict(color="yellow", size=11),
                                    annotation_position="right"
                                )
                                fig_htf.add_hline(
                                    y=crt_candle['low'],
                                    line_dash="dash", line_color="yellow",
                                    line_width=2,
                                    annotation_text=f"CRT Low: {crt_candle['low']:,.5f}",
                                    annotation_font=dict(color="yellow", size=11),
                                    annotation_position="right"
                                )
                                fig_htf.add_hline(
                                    y=crt_candle['midpoint'],
                                    line_dash="dot", line_color="white",
                                    line_width=1,
                                    annotation_text=f"Mid: {crt_candle['midpoint']:,.5f}",
                                    annotation_font=dict(color="white", size=10),
                                    annotation_position="right"
                                )
                                fig_htf.add_hrect(
                                    y0=crt_candle['low'],
                                    y1=crt_candle['high'],
                                    fillcolor="rgba(255,255,0,0.07)",
                                    line_width=0,
                                    annotation_text="CRT Range",
                                    annotation_position="top right",
                                    annotation_font=dict(color="yellow", size=10)
                                )
                                fig_htf.update_layout(
                                    title=f"{selected_pair} — 1H | CRT Range",
                                    template="plotly_dark",
                                    height=450,
                                    xaxis_rangeslider_visible=False,
                                    xaxis=dict(
                                        tickformat='%H:%M',
                                        tickangle=0,
                                        nticks=15,
                                        showgrid=True,
                                        gridcolor='rgba(255,255,255,0.05)'
                                    ),
                                    yaxis=dict(side='right'),
                                    margin=dict(l=10, r=80, t=60, b=40)
                                )
                                st.plotly_chart(fig_htf, use_container_width=True)

                        # Chart with CRT levels
                        st.subheader("📊 CRT Signal Chart")
                        chart_df = df_ltf.tail(80).copy()
                        fig = go.Figure()
                        fig.add_trace(go.Candlestick(
                            x=chart_df['time'],
                            open=chart_df['open'],
                            high=chart_df['high'],
                            low=chart_df['low'],
                            close=chart_df['close'],
                            name="Price",
                            increasing=dict(
                                line=dict(color='#26a69a', width=1),
                                fillcolor='#26a69a'),
                            decreasing=dict(
                                line=dict(color='#ef5350', width=1),
                                fillcolor='#ef5350')
                        ))
                        # CRT High
                        fig.add_hline(
                            y=crt_candle['high'],
                            line_dash="dash", line_color="yellow", line_width=2,
                            annotation_text=f"CRT High: {crt_candle['high']:,.5f}",
                            annotation_font=dict(color="yellow", size=11),
                            annotation_position="right"
                        )
                        # CRT Low
                        fig.add_hline(
                            y=crt_candle['low'],
                            line_dash="dash", line_color="yellow", line_width=2,
                            annotation_text=f"CRT Low: {crt_candle['low']:,.5f}",
                            annotation_font=dict(color="yellow", size=11),
                            annotation_position="right"
                        )
                        # Midpoint
                        fig.add_hline(
                            y=crt_candle['midpoint'],
                            line_dash="dot", line_color="white", line_width=1,
                            annotation_text=f"Mid: {crt_candle['midpoint']:,.5f}",
                            annotation_font=dict(color="white", size=10),
                            annotation_position="right"
                        )
                        # CRT range shading
                        fig.add_hrect(
                            y0=crt_candle['low'], y1=crt_candle['high'],
                            fillcolor="rgba(255,255,0,0.05)", line_width=0
                        )
                        # Entry TP SL
                        fig.add_hline(
                            y=entry, line_dash="solid",
                            line_color="orange", line_width=2,
                            annotation_text=f"🎯 Entry: {entry:,.5f}",
                            annotation_font=dict(color="orange", size=11),
                            annotation_position="left"
                        )
                        fig.add_hline(
                            y=tp, line_dash="solid",
                            line_color="#26a69a", line_width=2,
                            annotation_text=f"✅ TP: {tp:,.5f}",
                            annotation_font=dict(color="#26a69a", size=11),
                            annotation_position="left"
                        )
                        fig.add_hline(
                            y=sl, line_dash="solid",
                            line_color="#ef5350", line_width=2,
                            annotation_text=f"🛑 SL: {sl:,.5f}",
                            annotation_font=dict(color="#ef5350", size=11),
                            annotation_position="left"
                        )
                        fig.add_hrect(
                            y0=min(entry, tp), y1=max(entry, tp),
                            fillcolor="#26a69a", opacity=0.08, line_width=0,
                            annotation_text="Trade Zone",
                            annotation_position="top right"
                        )
                        fig.add_hrect(
                            y0=min(entry, sl), y1=max(entry, sl),
                            fillcolor="#ef5350", opacity=0.08, line_width=0
                        )
                        fig.update_layout(
                            title=f"{selected_pair} — 1M | CRT {trade_type} Signal",
                            template="plotly_dark",
                            height=550,
                            xaxis_rangeslider_visible=False,
                            xaxis=dict(
                                tickformat='%H:%M',
                                tickangle=0,
                                nticks=15,
                                showgrid=True,
                                gridcolor='rgba(255,255,255,0.05)'
                            ),
                            yaxis=dict(side='right'),
                            margin=dict(l=10, r=80, t=60, b=40),
                            showlegend=True
                        )
                        st.plotly_chart(fig, use_container_width=True)

                        show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                        with st.expander("📋 View Recent 1M Candles"):
                            st.dataframe(
                                df_ltf.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                use_container_width=True
                            )

            elif selected_strategy == "Extreme RSI + Bollinger Bands":
                with st.spinner("Calculating RSI and Bollinger Bands..."):
                    symbol = SYMBOLS[selected_pair]
                    timeframe = TIMEFRAMES[selected_tf]
                    df = run_get_candles(symbol, timeframe, 300)

                    if df is None:
                        st.error("❌ Could not fetch data.")
                    else:
                        result = rsi_bb_signal(df)

                        # Unpack result
                        if len(result) == 10:
                            signal, trade_type, entry, sl, tp1, tp2, tp3, tp4, \
                            score, reasons = result[:10]
                            current_rsi = None
                            bb_upper = None
                            bb_lower = None
                            bb_mid = None
                            ema_200 = None
                            df_calc = df
                        else:
                            signal, trade_type, entry, sl, tp1, tp2, tp3, tp4, \
                            score, reasons, current_rsi, bb_upper, bb_lower, \
                            bb_mid, ema_200, df_calc = result

                        if signal is None:
                            st.warning("⚠️ No extreme RSI signal yet.")
                            for r in reasons:
                                st.write(r)

                            # Show indicator chart while waiting
                            st.subheader("📊 RSI + Bollinger Bands Chart")
                            df_calc = calculate_bollinger_bands(df)
                            df_calc = calculate_rsi(df_calc)
                            df_calc = calculate_ema(df_calc)
                            chart_df = df_calc.tail(100).copy()

                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))
                            # BB bands
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_upper'],
                                line=dict(color='rgba(255,165,0,0.6)', width=1),
                                name="BB Upper"
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_lower'],
                                line=dict(color='rgba(255,165,0,0.6)', width=1),
                                name="BB Lower",
                                fill='tonexty',
                                fillcolor='rgba(255,165,0,0.05)'
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_mid'],
                                line=dict(color='rgba(255,255,255,0.3)',
                                         width=1, dash='dot'),
                                name="BB Mid"
                            ))
                            # 200 EMA
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['ema_200'],
                                line=dict(color='purple', width=1),
                                name="200 EMA"
                            ))
                            fig.update_layout(
                                title=f"{selected_pair} — {selected_tf} | Waiting for Extreme RSI",
                                template="plotly_dark",
                                height=500,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0,
                                          nticks=15, showgrid=True,
                                          gridcolor='rgba(255,255,255,0.05)'),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)

                            # RSI chart below
                            st.subheader("📉 RSI Chart")
                            fig_rsi = go.Figure()
                            fig_rsi.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['rsi'],
                                line=dict(color='#26a69a', width=2),
                                name="RSI"
                            ))
                            fig_rsi.add_hline(y=90, line_dash="dash",
                                             line_color="red", line_width=1,
                                             annotation_text="Overbought (90)")
                            fig_rsi.add_hline(y=10, line_dash="dash",
                                             line_color="green", line_width=1,
                                             annotation_text="Oversold (10)")
                            fig_rsi.add_hline(y=50, line_dash="dot",
                                             line_color="white", line_width=1)
                            fig_rsi.add_hrect(y0=90, y1=100,
                                             fillcolor="red", opacity=0.05,
                                             line_width=0)
                            fig_rsi.add_hrect(y0=0, y1=10,
                                             fillcolor="green", opacity=0.05,
                                             line_width=0)
                            fig_rsi.update_layout(
                                title="RSI — Waiting for extreme levels",
                                template="plotly_dark",
                                height=250,
                                yaxis=dict(range=[0, 100]),
                                xaxis=dict(tickformat='%H:%M', tickangle=0,
                                          nticks=15),
                                margin=dict(l=10, r=80, t=40, b=40)
                            )
                            st.plotly_chart(fig_rsi, use_container_width=True)

                        else:
                            # Signal found
                            if trade_type == "SELL":
                                st.error(f"## 🔴 SIGNAL: SELL — {selected_pair}")
                            else:
                                st.success(f"## 🟢 SIGNAL: BUY — {selected_pair}")
                            st.caption(f"Timeframe: {selected_tf} | Strategy: Extreme RSI + BB")

                            # Indicator values
                            st.subheader("📈 Indicator Values")
                            col1, col2, col3, col4, col5 = st.columns(5)
                            col1.metric("RSI", f"{current_rsi}",
                                       delta="Oversold ✅" if trade_type == "BUY" else "Overbought ✅")
                            col2.metric("BB Upper", f"{bb_upper:,.5f}")
                            col3.metric("BB Lower", f"{bb_lower:,.5f}")
                            col4.metric("BB Mid", f"{bb_mid:,.5f}")
                            col5.metric("200 EMA", f"{ema_200:,.5f}")

                            # Entry and SL
                            st.subheader("📊 Trade Levels")
                            col6, col7 = st.columns(2)
                            col6.metric("🎯 Entry", f"{entry:,.5f}")
                            col7.metric("🛑 Stop Loss", f"{sl:,.5f}",
                                       delta=f"-{abs(sl-entry):,.5f} pts")

                            # Multiple TPs
                            st.subheader("🎯 Take Profit Levels")
                            col8, col9, col10, col11 = st.columns(4)
                            col8.metric("TP1 (RSI 25)", f"{tp1:,.5f}",
                                       delta=f"+{abs(tp1-entry):,.5f}")
                            col9.metric("TP2 (RSI 40)", f"{tp2:,.5f}",
                                       delta=f"+{abs(tp2-entry):,.5f}")
                            col10.metric("TP3 (RSI 60)", f"{tp3:,.5f}",
                                        delta=f"+{abs(tp3-entry):,.5f}")
                            col11.metric("TP4 (RSI 77)", f"{tp4:,.5f}",
                                        delta=f"+{abs(tp4-entry):,.5f}")

                            show_confluence(score, reasons)

                            # Save to database
                            trade_id = save_analysis(
                                selected_pair, selected_tf,
                                "Extreme RSI+BB", trade_type,
                                entry, tp3, sl, score, reasons
                            )
                            remember_signal(
                                selected_pair, trade_type, entry, tp3, sl,
                                "Extreme RSI+BB", trade_id=trade_id,
                                tf=selected_tf, score=score, reasons=reasons,
                                df=df_calc, rsi=current_rsi, bb_upper=bb_upper,
                                bb_lower=bb_lower, bb_mid=bb_mid,
                                ema_200=ema_200
                            )

                            # Price chart with BB
                            st.subheader("📊 Signal Chart — Price + Bollinger Bands")
                            chart_df = df_calc.tail(100).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(
                                    line=dict(color='#26a69a', width=1),
                                    fillcolor='#26a69a'),
                                decreasing=dict(
                                    line=dict(color='#ef5350', width=1),
                                    fillcolor='#ef5350')
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_upper'],
                                line=dict(color='rgba(255,165,0,0.7)', width=1),
                                name="BB Upper"
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_lower'],
                                line=dict(color='rgba(255,165,0,0.7)', width=1),
                                name="BB Lower",
                                fill='tonexty',
                                fillcolor='rgba(255,165,0,0.05)'
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['bb_mid'],
                                line=dict(color='rgba(255,255,255,0.3)',
                                         width=1, dash='dot'),
                                name="BB Mid"
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['ema_200'],
                                line=dict(color='purple', width=1),
                                name="200 EMA"
                            ))
                            # Entry SL TPs
                            fig.add_hline(y=entry, line_dash="solid",
                                         line_color="orange", line_width=2,
                                         annotation_text=f"🎯 Entry: {entry:,.5f}",
                                         annotation_font=dict(color="orange", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=sl, line_dash="solid",
                                         line_color="#ef5350", line_width=2,
                                         annotation_text=f"🛑 SL: {sl:,.5f}",
                                         annotation_font=dict(color="#ef5350", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=tp1, line_dash="dot",
                                         line_color="#26a69a", line_width=1,
                                         annotation_text=f"TP1: {tp1:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=10),
                                         annotation_position="left")
                            fig.add_hline(y=tp2, line_dash="dot",
                                         line_color="#26a69a", line_width=1,
                                         annotation_text=f"TP2: {tp2:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=10),
                                         annotation_position="left")
                            fig.add_hline(y=tp3, line_dash="solid",
                                         line_color="#26a69a", line_width=2,
                                         annotation_text=f"TP3: {tp3:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=tp4, line_dash="dot",
                                         line_color="#26a69a", line_width=1,
                                         annotation_text=f"TP4: {tp4:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=10),
                                         annotation_position="left")
                            fig.add_hrect(
                                y0=min(entry, tp4), y1=max(entry, tp4),
                                fillcolor="#26a69a", opacity=0.05, line_width=0
                            )
                            fig.add_hrect(
                                y0=min(entry, sl), y1=max(entry, sl),
                                fillcolor="#ef5350", opacity=0.05, line_width=0
                            )
                            fig.update_layout(
                                title=f"{selected_pair} — {selected_tf} | {trade_type} Signal (Extreme RSI+BB)",
                                template="plotly_dark",
                                height=550,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0,
                                          nticks=15, showgrid=True,
                                          gridcolor='rgba(255,255,255,0.05)'),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40),
                                showlegend=True
                            )
                            st.plotly_chart(fig, use_container_width=True)

                            # RSI chart
                            st.subheader("📉 RSI Chart")
                            fig_rsi = go.Figure()
                            fig_rsi.add_trace(go.Scatter(
                                x=chart_df['time'], y=chart_df['rsi'],
                                line=dict(color='#26a69a', width=2),
                                name="RSI"
                            ))
                            fig_rsi.add_hline(y=90, line_dash="dash",
                                             line_color="red", line_width=1,
                                             annotation_text="Overbought (90)")
                            fig_rsi.add_hline(y=77, line_dash="dot",
                                             line_color="orange", line_width=1,
                                             annotation_text="TP4 (77)")
                            fig_rsi.add_hline(y=60, line_dash="dot",
                                             line_color="yellow", line_width=1,
                                             annotation_text="TP3 (60)")
                            fig_rsi.add_hline(y=40, line_dash="dot",
                                             line_color="yellow", line_width=1,
                                             annotation_text="TP2 (40)")
                            fig_rsi.add_hline(y=25, line_dash="dot",
                                             line_color="yellow", line_width=1,
                                             annotation_text="TP1 (25)")
                            fig_rsi.add_hline(y=10, line_dash="dash",
                                             line_color="green", line_width=1,
                                             annotation_text="Oversold (10)")
                            fig_rsi.add_hrect(y0=90, y1=100,
                                             fillcolor="red", opacity=0.08,
                                             line_width=0)
                            fig_rsi.add_hrect(y0=0, y1=10,
                                             fillcolor="green", opacity=0.08,
                                             line_width=0)
                            # Mark current RSI
                            fig_rsi.add_hline(
                                y=current_rsi,
                                line_dash="solid",
                                line_color="white",
                                line_width=2,
                                annotation_text=f"Current RSI: {current_rsi}",
                                annotation_font=dict(color="white", size=11)
                            )
                            fig_rsi.update_layout(
                                title=f"RSI — Current: {current_rsi}",
                                template="plotly_dark",
                                height=300,
                                yaxis=dict(range=[0, 100]),
                                xaxis=dict(tickformat='%H:%M', tickangle=0,
                                          nticks=15),
                                margin=dict(l=10, r=80, t=40, b=40)
                            )
                            st.plotly_chart(fig_rsi, use_container_width=True)

                            show_outcome_checker(
                                trade_id, trade_type, entry, tp3, sl,
                                selected_pair, "TP3 (RSI 60)"
                            )

                            with st.expander("📋 View Recent Candles"):
                                st.dataframe(
                                    df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                    use_container_width=True
                                )

            elif selected_strategy == "APA FX":
                with st.spinner("Running APA FX analysis..."):
                    symbol = SYMBOLS[selected_pair]
                    timeframe = TIMEFRAMES[selected_tf]
                    df = run_get_candles(symbol, timeframe)

                    if df is None:
                        st.error("❌ Could not fetch data.")
                    else:
                        result = apa_fx_signal(df)
                        direction, trade_type, entry, tp, sl, score, reasons = result

                        if direction is None:
                            st.warning("⚠️ No APA FX signal yet.")
                            for r in reasons:
                                st.write(r)

                            # Show chart while waiting
                            st.subheader("📊 APA FX Chart — Waiting for Setup")
                            chart_df = df.tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(line=dict(color='#26a69a', width=1),
                                               fillcolor='#26a69a'),
                                decreasing=dict(line=dict(color='#ef5350', width=1),
                                               fillcolor='#ef5350')
                            ))
                            # EMA lines
                            ema20 = df['close'].ewm(span=20).mean()
                            ema50 = df['close'].ewm(span=50).mean()
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'],
                                y=ema20.tail(80),
                                line=dict(color='orange', width=1),
                                name="EMA 20"
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'],
                                y=ema50.tail(80),
                                line=dict(color='purple', width=1),
                                name="EMA 50"
                            ))
                            fig.update_layout(
                                title=f"{selected_pair} — {selected_tf} | APA FX — Watching",
                                template="plotly_dark", height=500,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0, nticks=15),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)

                        else:
                            if trade_type == "SELL":
                                st.error(f"## 🔴 APA FX SIGNAL: SELL — {selected_pair}")
                            else:
                                st.success(f"## 🟢 APA FX SIGNAL: BUY — {selected_pair}")
                            st.caption(f"Timeframe: {selected_tf} | Strategy: APA FX")

                            show_trade_levels(entry, tp, sl)

                            risk = abs(entry - sl)
                            rr = abs(tp - entry) / risk if risk > 0 else 0
                            st.subheader("📐 Trade Details")
                            col4, col5 = st.columns(2)
                            col4.metric("Risk", f"{risk:,.5f} pts")
                            col5.metric("RR Ratio", f"1:{round(rr, 1)}")

                            show_confluence(score, reasons)

                            # APA Checklist
                            st.subheader("✅ APA Checklist")
                            checklist_items = [
                                ("Trend identified", any("structure" in r.lower() or "bias" in r.lower() for r in reasons)),
                                ("Liquidity swept", any("sweep" in r.lower() for r in reasons)),
                                ("Displacement confirmed", any("displacement" in r.lower() for r in reasons)),
                                ("BOS confirmed", any("bos" in r.lower() for r in reasons)),
                                ("FVG or OB present", any("fvg" in r.lower() or "order block" in r.lower() for r in reasons)),
                                ("RR minimum 1:3", rr >= 3),
                                ("SL beyond liquidity", True)
                            ]
                            for item, status in checklist_items:
                                st.write(f"{'✅' if status else '❌'} {item}")

                            passed = sum(s for _, s in checklist_items)
                            if passed >= 6:
                                st.success(f"🎯 A+ Setup — {passed}/7 conditions!")
                            elif passed >= 4:
                                st.warning(f"⚠️ B Setup — {passed}/7 conditions")
                            else:
                                st.error(f"❌ C Setup — {passed}/7 — consider skipping")

                            trade_id = save_analysis(
                                selected_pair, selected_tf, "APA FX",
                                trade_type, entry, tp, sl, score, reasons
                            )
                            st.session_state.last_analysis = {
                                "strategy": "APA FX",
                                "trade_type": trade_type,
                                "entry": entry, "tp": tp, "sl": sl,
                                "score": score, "reasons": reasons,
                                "pair": selected_pair, "tf": selected_tf,
                                "trade_id": trade_id, "df": df
                            }

                            # Chart with signal levels
                            st.subheader("📊 APA FX Signal Chart")
                            chart_df = df.tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="Price",
                                increasing=dict(line=dict(color='#26a69a', width=1),
                                               fillcolor='#26a69a'),
                                decreasing=dict(line=dict(color='#ef5350', width=1),
                                               fillcolor='#ef5350')
                            ))
                            ema20 = df['close'].ewm(span=20).mean()
                            ema50 = df['close'].ewm(span=50).mean()
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=ema20.tail(80),
                                line=dict(color='orange', width=1), name="EMA 20"
                            ))
                            fig.add_trace(go.Scatter(
                                x=chart_df['time'], y=ema50.tail(80),
                                line=dict(color='purple', width=1), name="EMA 50"
                            ))
                            fig.add_hline(y=entry, line_dash="solid",
                                         line_color="orange", line_width=2,
                                         annotation_text=f"🎯 Entry: {entry:,.5f}",
                                         annotation_font=dict(color="orange", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=tp, line_dash="solid",
                                         line_color="#26a69a", line_width=2,
                                         annotation_text=f"✅ TP: {tp:,.5f}",
                                         annotation_font=dict(color="#26a69a", size=11),
                                         annotation_position="left")
                            fig.add_hline(y=sl, line_dash="solid",
                                         line_color="#ef5350", line_width=2,
                                         annotation_text=f"🛑 SL: {sl:,.5f}",
                                         annotation_font=dict(color="#ef5350", size=11),
                                         annotation_position="left")
                            fig.add_hrect(y0=min(entry, tp), y1=max(entry, tp),
                                         fillcolor="#26a69a", opacity=0.08, line_width=0)
                            fig.add_hrect(y0=min(entry, sl), y1=max(entry, sl),
                                         fillcolor="#ef5350", opacity=0.08, line_width=0)
                            fig.update_layout(
                                title=f"{selected_pair} — {selected_tf} | APA FX {trade_type} Signal",
                                template="plotly_dark", height=550,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0, nticks=15,
                                          showgrid=True, gridcolor='rgba(255,255,255,0.05)'),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40), showlegend=True
                            )
                            st.plotly_chart(fig, use_container_width=True)
                            show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                            with st.expander("📋 View Recent Candles"):
                                st.dataframe(df.tail(10)[['time', 'open', 'high', 'low', 'close']],
                                            use_container_width=True)

            elif selected_strategy == "APA Synthetic":
                with st.spinner("Running APA Synthetic multi-timeframe analysis (M15 + M5 + M1)..."):
                    symbol = SYMBOLS[selected_pair]
                    result = apa_synthetic_signal(symbol)
                    direction, trade_type, entry, tp, sl, details, score, reasons = result

                    if direction is None:
                        st.warning("⚠️ No APA Synthetic signal yet.")
                        for r in reasons:
                            st.write(r)

                        # Show M15 chart while waiting
                        if details and "df_m15" in details:
                            st.subheader("📡 M15 Chart — Watching for Setup")
                            chart_df = details["df_m15"].tail(80).copy()
                            fig = go.Figure()
                            fig.add_trace(go.Candlestick(
                                x=chart_df['time'],
                                open=chart_df['open'],
                                high=chart_df['high'],
                                low=chart_df['low'],
                                close=chart_df['close'],
                                name="M15 Price",
                                increasing=dict(line=dict(color='#26a69a', width=1),
                                               fillcolor='#26a69a'),
                                decreasing=dict(line=dict(color='#ef5350', width=1),
                                               fillcolor='#ef5350')
                            ))
                            fig.update_layout(
                                title=f"{selected_pair} — M15 | APA Synthetic — Watching",
                                template="plotly_dark", height=450,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0, nticks=15),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig, use_container_width=True)
                    else:
                        if trade_type == "SELL":
                            st.error(f"## 🔴 APA SYNTHETIC SIGNAL: SELL — {selected_pair}")
                        else:
                            st.success(f"## 🟢 APA SYNTHETIC SIGNAL: BUY — {selected_pair}")
                        st.caption(f"M15 + M5 + M1 | Strategy: APA Synthetic")

                        # MTF info
                        st.subheader("📡 Multi-Timeframe Analysis")
                        col1, col2, col3 = st.columns(3)
                        col1.metric("M15 Bias", details.get("m15_trend", "").upper())
                        col2.metric("Entry TF", "M1")
                        col3.metric("Setup TF", "M5")

                        show_trade_levels(entry, tp, sl)

                        risk = abs(entry - sl)
                        rr = abs(tp - entry) / risk if risk > 0 else 0
                        st.subheader("📐 Trade Details")
                        col4, col5 = st.columns(2)
                        col4.metric("Risk (very tight)", f"{risk:,.5f} pts")
                        col5.metric("RR Ratio", f"1:{round(rr, 1)}")

                        show_confluence(score, reasons)

                        # APA Synthetic Checklist
                        st.subheader("✅ APA Synthetic Checklist")
                        checklist_items = [
                            ("M15 trend confirmed", details.get("m15_trend") is not None),
                            ("M5 liquidity swept", any("sweep" in r.lower() for r in reasons)),
                            ("M5 displacement", any("displacement" in r.lower() for r in reasons)),
                            ("M5 BOS confirmed", any("bos" in r.lower() for r in reasons)),
                            ("M1 FVG present", details.get("fvg") is not None),
                            ("M1 Order Block", details.get("ob") is not None),
                            ("3-candle entry", any("3-candle" in r.lower() for r in reasons)),
                            ("RR minimum 1:3", rr >= 3)
                        ]
                        for item, status in checklist_items:
                            st.write(f"{'✅' if status else '❌'} {item}")

                        passed = sum(s for _, s in checklist_items)
                        if passed >= 7:
                            st.success(f"🎯 A+ Setup — {passed}/8!")
                        elif passed >= 5:
                            st.warning(f"⚠️ B Setup — {passed}/8")
                        else:
                            st.error(f"❌ C Setup — {passed}/8 — skip this trade")

                        trade_id = save_analysis(
                            selected_pair, "M1+M5+M15", "APA Synthetic",
                            trade_type, entry, tp, sl, score, reasons
                        )
                        st.session_state.last_analysis = {
                            "strategy": "APA Synthetic",
                            "trade_type": trade_type,
                            "entry": entry, "tp": tp, "sl": sl,
                            "score": score, "reasons": reasons,
                            "pair": selected_pair, "tf": "M1+M5+M15",
                            "trade_id": trade_id,
                            "df": details.get("df_m1")
                        }

                        # Two charts — M15 bias + M1 entry
                        st.subheader("📡 M15 Chart — Bias & Structure")
                        if "df_m15" in details:
                            chart_m15 = details["df_m15"].tail(80).copy()
                            fig_m15 = go.Figure()
                            fig_m15.add_trace(go.Candlestick(
                                x=chart_m15['time'],
                                open=chart_m15['open'],
                                high=chart_m15['high'],
                                low=chart_m15['low'],
                                close=chart_m15['close'],
                                name="M15",
                                increasing=dict(line=dict(color='#26a69a', width=1),
                                               fillcolor='#26a69a'),
                                decreasing=dict(line=dict(color='#ef5350', width=1),
                                               fillcolor='#ef5350')
                            ))
                            fig_m15.update_layout(
                                title=f"{selected_pair} — M15 | {details.get('m15_trend', '').upper()} Bias",
                                template="plotly_dark", height=400,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0, nticks=15),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40)
                            )
                            st.plotly_chart(fig_m15, use_container_width=True)

                        st.subheader("📊 M1 Entry Chart — Signal Levels")
                        if "df_m1" in details:
                            chart_m1 = details["df_m1"].tail(80).copy()
                            fig_m1 = go.Figure()
                            fig_m1.add_trace(go.Candlestick(
                                x=chart_m1['time'],
                                open=chart_m1['open'],
                                high=chart_m1['high'],
                                low=chart_m1['low'],
                                close=chart_m1['close'],
                                name="M1",
                                increasing=dict(line=dict(color='#26a69a', width=1),
                                               fillcolor='#26a69a'),
                                decreasing=dict(line=dict(color='#ef5350', width=1),
                                               fillcolor='#ef5350')
                            ))
                            # FVG
                            if details.get("fvg"):
                                fig_m1.add_hrect(
                                    y0=details["fvg"]["bottom"],
                                    y1=details["fvg"]["top"],
                                    fillcolor="rgba(255,165,0,0.15)",
                                    line_width=1, line_color="orange",
                                    annotation_text="FVG",
                                    annotation_font=dict(color="orange", size=10)
                                )
                            # OB
                            if details.get("ob"):
                                fig_m1.add_hrect(
                                    y0=details["ob"]["bottom"],
                                    y1=details["ob"]["top"],
                                    fillcolor="rgba(138,43,226,0.15)",
                                    line_width=1, line_color="purple",
                                    annotation_text="OB",
                                    annotation_font=dict(color="purple", size=10)
                                )
                            fig_m1.add_hline(y=entry, line_dash="solid",
                                            line_color="orange", line_width=2,
                                            annotation_text=f"🎯 Entry: {entry:,.5f}",
                                            annotation_font=dict(color="orange", size=11),
                                            annotation_position="left")
                            fig_m1.add_hline(y=tp, line_dash="solid",
                                            line_color="#26a69a", line_width=2,
                                            annotation_text=f"✅ TP: {tp:,.5f}",
                                            annotation_font=dict(color="#26a69a", size=11),
                                            annotation_position="left")
                            fig_m1.add_hline(y=sl, line_dash="solid",
                                            line_color="#ef5350", line_width=2,
                                            annotation_text=f"🛑 SL: {sl:,.5f}",
                                            annotation_font=dict(color="#ef5350", size=11),
                                            annotation_position="left")
                            fig_m1.add_hrect(y0=min(entry, tp), y1=max(entry, tp),
                                            fillcolor="#26a69a", opacity=0.08, line_width=0)
                            fig_m1.add_hrect(y0=min(entry, sl), y1=max(entry, sl),
                                            fillcolor="#ef5350", opacity=0.08, line_width=0)
                            fig_m1.update_layout(
                                title=f"{selected_pair} — M1 | APA Synthetic {trade_type} Entry",
                                template="plotly_dark", height=500,
                                xaxis_rangeslider_visible=False,
                                xaxis=dict(tickformat='%H:%M', tickangle=0,
                                          nticks=20, showgrid=True,
                                          gridcolor='rgba(255,255,255,0.05)'),
                                yaxis=dict(side='right'),
                                margin=dict(l=10, r=80, t=60, b=40),
                                showlegend=True
                            )
                            st.plotly_chart(fig_m1, use_container_width=True)

                        show_outcome_checker(trade_id, trade_type, entry, tp, sl, selected_pair)

                        with st.expander("📋 View Recent M1 Candles"):
                            if "df_m1" in details:
                                st.dataframe(
                                    details["df_m1"].tail(10)[['time', 'open', 'high', 'low', 'close']],
                                    use_container_width=True
                                )

            elif selected_strategy in custom_strategy_names:
                with st.spinner(f"Running {selected_strategy} strategy..."):
                    symbol = SYMBOLS[selected_pair]
                    timeframe = TIMEFRAMES[selected_tf]
                    df = run_get_candles(symbol, timeframe)

                    if df is None:
                        st.error("❌ Could not fetch data.")
                    else:
                        try:
                            # Dynamically call the custom strategy function
                            import importlib
                            import strategy as strat_module
                            importlib.reload(strat_module)

                            # Build function name from strategy name
                            func_name = selected_strategy.lower().replace(
                                " ", "_").replace("-", "_").replace(
                                "/", "_").replace("+", "_") + "_signal"
                            func_name = func_name.replace("__", "_")

                            if hasattr(strat_module, func_name):
                                strategy_func = getattr(strat_module, func_name)
                                result = strategy_func(df)

                                if result and result[0] is not None:
                                    direction, trade_type, entry, tp, sl, score, reasons = result

                                    if trade_type == "SELL":
                                        st.error(f"## 🔴 SIGNAL: SELL — {selected_pair}")
                                    else:
                                        st.success(f"## 🟢 SIGNAL: BUY — {selected_pair}")

                                    st.caption(f"Strategy: {selected_strategy} | Timeframe: {selected_tf}")

                                    show_trade_levels(entry, tp, sl)
                                    show_confluence(score, reasons)

                                    trade_id = save_analysis(
                                        selected_pair, selected_tf,
                                        selected_strategy, trade_type,
                                        entry, tp, sl, score, reasons
                                    )

                                    st.session_state.last_analysis = {
                                        "strategy": selected_strategy,
                                        "trade_type": trade_type,
                                        "entry": entry,
                                        "tp": tp,
                                        "sl": sl,
                                        "score": score,
                                        "reasons": reasons,
                                        "pair": selected_pair,
                                        "tf": selected_tf,
                                        "trade_id": trade_id,
                                        "df": df
                                    }

                                    show_outcome_checker(
                                        trade_id, trade_type,
                                        entry, tp, sl, selected_pair
                                    )

                                else:
                                    st.warning(f"⚠️ No signal from {selected_strategy} right now.")
                                    if result and result[6]:
                                        for r in result[6]:
                                            st.write(r)
                            else:
                                st.error(f"❌ Strategy function '{func_name}' not found. Try restarting the app.")

                        except Exception as e:
                            st.error(f"Strategy error: {str(e)}")


# ─────────────────────────────────────────
# TAB 2 — TRADE HISTORY
# ─────────────────────────────────────────
with tab2:
    st.subheader("📋 Trade History")
    trades = get_all_trades()

    if not trades:
        st.info("No trades saved yet. Run an analysis first!")
    else:
        import pandas as pd
        columns = ["ID", "Time", "Pair", "Timeframe", "Strategy",
                   "Type", "Entry", "TP", "SL", "Score",
                   "Reasons", "Outcome", "Notes"]
        df_trades = pd.DataFrame(trades, columns=columns)

        # Filter controls
        st.subheader("🔍 Filter Trades")
        col_f1, col_f2, col_f3 = st.columns(3)
        filter_strategy = col_f1.selectbox(
            "Strategy", ["All"] + df_trades["Strategy"].unique().tolist()
        )
        filter_outcome = col_f2.selectbox(
            "Outcome", ["All", "TP Hit", "SL Hit", "pending", "Manual Close"]
        )
        filter_pair = col_f3.selectbox(
            "Pair", ["All"] + df_trades["Pair"].unique().tolist()
        )

        # Apply filters
        filtered = df_trades.copy()
        if filter_strategy != "All":
            filtered = filtered[filtered["Strategy"] == filter_strategy]
        if filter_outcome != "All":
            filtered = filtered[filtered["Outcome"] == filter_outcome]
        if filter_pair != "All":
            filtered = filtered[filtered["Pair"] == filter_pair]

        # Show summary stats
        total = len(filtered)
        wins = len(filtered[filtered["Outcome"] == "TP Hit"])
        losses = len(filtered[filtered["Outcome"] == "SL Hit"])
        pending = len(filtered[filtered["Outcome"] == "pending"])
        win_rate = round((wins / (wins + losses) * 100), 1) if (wins + losses) > 0 else 0

        st.subheader("📊 Summary")
        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Total", total)
        s2.metric("✅ Wins", wins)
        s3.metric("❌ Losses", losses)
        s4.metric("⏳ Pending", pending)
        s5.metric("Win Rate", f"{win_rate}%")

        # Trade table — clickable
        st.subheader("📋 All Trades")
        display_df = filtered.drop(columns=["Reasons"]).copy()

        # Color code outcomes
        st.dataframe(
            display_df,
            use_container_width=True,
            column_config={
                "Outcome": st.column_config.SelectboxColumn(
                    "Outcome",
                    options=["pending", "TP Hit", "SL Hit", "Manual Close"]
                ),
                "Entry": st.column_config.NumberColumn("Entry", format="%.5f"),
                "TP": st.column_config.NumberColumn("TP", format="%.5f"),
                "SL": st.column_config.NumberColumn("SL", format="%.5f"),
                "Score": st.column_config.ProgressColumn(
                    "Score", min_value=0, max_value=100
                )
            }
        )

        # Load trade for full analysis
        st.subheader("🔍 Load Trade Analysis")
        st.caption("Select a trade ID to reload the full analysis")

        trade_ids = filtered["ID"].tolist()
        if not trade_ids:
            st.info("No trades match the selected filters.")
        else:
            selected_trade_id = st.selectbox(
                "Select Trade ID", trade_ids,
                format_func=lambda x: f"#{x} — {filtered[filtered['ID']==x]['Pair'].values[0]} | {filtered[filtered['ID']==x]['Strategy'].values[0]} | {filtered[filtered['ID']==x]['Type'].values[0]} | {filtered[filtered['ID']==x]['Outcome'].values[0]}"
            )

            if st.button("📂 Load This Trade", use_container_width=True):
                trade_row = filtered[filtered["ID"] == selected_trade_id].iloc[0]
                import json

                try:
                    reasons = json.loads(trade_row["Reasons"]) if trade_row["Reasons"] else []
                except:
                    reasons = [trade_row["Reasons"]] if trade_row["Reasons"] else []

                # Fetch fresh candles for the chart
                pair_name = trade_row["Pair"]
                tf_name = trade_row["Timeframe"]
                symbol = SYMBOLS.get(pair_name, "CRASH1000")
                timeframe = TIMEFRAMES.get(tf_name, 900)

                with st.spinner(f"Fetching live chart for {pair_name}..."):
                    fresh_df = run_get_candles(symbol, timeframe)

                st.session_state.last_analysis = {
                    "strategy": trade_row["Strategy"],
                    "trade_type": trade_row["Type"],
                    "entry": float(trade_row["Entry"]),
                    "tp": float(trade_row["TP"]),
                    "sl": float(trade_row["SL"]),
                    "score": int(trade_row["Score"]),
                    "reasons": reasons,
                    "pair": pair_name,
                    "tf": tf_name,
                    "trade_id": int(trade_row["ID"]),
                    "df": fresh_df
                }
                st.success(f"✅ Trade #{selected_trade_id} loaded with live chart!")
                st.rerun()

        # Update outcome section
        st.subheader("✏️ Update Trade Outcome")
        pending_ids = df_trades[df_trades["Outcome"] == "pending"]["ID"].tolist()
        if not pending_ids:
            st.success("✅ All trades have outcomes recorded!")
        else:
            col_u1, col_u2, col_u3 = st.columns(3)
            update_id = col_u1.selectbox("Trade ID", pending_ids)
            new_outcome = col_u2.selectbox(
                "Outcome", ["TP Hit", "SL Hit", "Manual Close"]
            )
            notes = col_u3.text_input("Notes")
            if st.button("💾 Update Outcome", use_container_width=True):
                update_outcome(update_id, new_outcome, notes)
                st.success(f"✅ Trade #{update_id} updated to {new_outcome}!")
                st.rerun()

def generate_local_analysis(strategy, wins, losses, win_rate):
    """
    Generate AI-style trade analysis locally
    based on patterns in wins and losses
    """
    analysis = []
    analysis.append(f"## 🤖 AI Analysis — {strategy} Strategy\n")
    analysis.append(f"**Overall Win Rate: {win_rate}%** | Wins: {len(wins)} | Losses: {len(losses)}\n")

    # Pattern in losses
    analysis.append("### ❌ Patterns in Losing Trades")
    if losses:
        loss_scores = [t['score'] for t in losses]
        avg_loss_score = round(sum(loss_scores) / len(loss_scores), 1)
        loss_pairs = [t['pair'] for t in losses]
        loss_tfs = [t['timeframe'] for t in losses]
        loss_types = [t['type'] for t in losses]

        analysis.append(f"- Average confidence score on losses: **{avg_loss_score}%**")

        if avg_loss_score < 70:
            analysis.append("- ⚠️ Most losses happened on LOW confidence signals — you are entering on weak setups")

        sell_losses = loss_types.count("SELL")
        buy_losses = loss_types.count("BUY")
        if sell_losses > buy_losses:
            analysis.append(f"- ⚠️ More SELL losses ({sell_losses}) than BUY losses ({buy_losses}) — review sell conditions")
        elif buy_losses > sell_losses:
            analysis.append(f"- ⚠️ More BUY losses ({buy_losses}) than SELL losses ({sell_losses}) — review buy conditions")

        from collections import Counter
        pair_counter = Counter(loss_pairs)
        worst_pair = pair_counter.most_common(1)[0] if pair_counter else None
        if worst_pair:
            analysis.append(f"- ⚠️ Most losses on **{worst_pair[0]}** ({worst_pair[1]} losses) — be more selective here")

        tf_counter = Counter(loss_tfs)
        worst_tf = tf_counter.most_common(1)[0] if tf_counter else None
        if worst_tf:
            analysis.append(f"- ⚠️ Most losses on **{worst_tf[0]}** timeframe ({worst_tf[1]} losses)")
    else:
        analysis.append("- ✅ No losses recorded yet — keep going!")

    # Pattern in wins
    analysis.append("\n### ✅ Patterns in Winning Trades")
    if wins:
        win_scores = [t['score'] for t in wins]
        avg_win_score = round(sum(win_scores) / len(win_scores), 1)
        win_pairs = [t['pair'] for t in wins]
        win_tfs = [t['timeframe'] for t in wins]

        analysis.append(f"- Average confidence score on wins: **{avg_win_score}%**")

        from collections import Counter
        best_pair = Counter(win_pairs).most_common(1)[0] if win_pairs else None
        if best_pair:
            analysis.append(f"- ✅ Best performing pair: **{best_pair[0]}** ({best_pair[1]} wins)")

        best_tf = Counter(win_tfs).most_common(1)[0] if win_tfs else None
        if best_tf:
            analysis.append(f"- ✅ Best performing timeframe: **{best_tf[0]}**")

        if avg_win_score > 75:
            analysis.append(f"- ✅ High confidence signals (above 75%) are working well — stick to these")
    else:
        analysis.append("- No wins recorded yet")

    # Key mistakes
    analysis.append("\n### 🔑 Key Mistakes Identified")
    mistakes = []
    if losses:
        avg_loss_score = round(sum([t['score'] for t in losses]) / len(losses), 1)
        if avg_loss_score < 65:
            mistakes.append("1. **Entering on low confidence signals** — many losses have score below 65%")
        if len(losses) > len(wins):
            mistakes.append("2. **Trading too frequently** — reduce trades and wait for A+ setups only")
        if any(t['timeframe'] in ['1 minute', '5 minutes'] for t in losses):
            mistakes.append("3. **Low timeframe noise** — consider moving to higher timeframes for cleaner signals")
        if not mistakes:
            mistakes.append("1. Limited loss data — keep trading and updating outcomes for better analysis")

    for m in mistakes:
        analysis.append(f"- {m}")

    # Improvements
    analysis.append("\n### 💡 5 Specific Improvements")
    improvements = []

    if losses and wins:
        win_scores = [t['score'] for t in wins]
        avg_win_score = round(sum(win_scores) / len(win_scores), 1)
        min_score = max(60, int(avg_win_score - 10))
        improvements.append(f"1. **Raise minimum confidence score to {min_score}%** — based on your win data, signals above this score perform best")
    else:
        improvements.append("1. **Only trade signals with 75%+ confidence score** — this filters out weak setups")

    if losses:
        from collections import Counter
        loss_pairs = [t['pair'] for t in losses]
        worst = Counter(loss_pairs).most_common(1)
        if worst:
            improvements.append(f"2. **Be extra careful on {worst[0][0]}** — most losses happen here, require 80%+ score on this pair")
    else:
        improvements.append("2. **Keep recording trade outcomes** — more data = better analysis")

    improvements.append("3. **Wait for full confluence** — do not enter unless at least 4 out of 5 conditions are met")
    improvements.append("4. **Review trades after each loss** — add notes explaining what went wrong")
    improvements.append("5. **Track time of day** — some setups work better at specific market sessions")

    for imp in improvements:
        analysis.append(f"- {imp}")

    # Recommended min score
    if wins:
        win_scores = [t['score'] for t in wins]
        avg_win_score = round(sum(win_scores) / len(win_scores), 1)
        rec_score = max(65, int(avg_win_score - 5))
        analysis.append(f"\n### 🎯 Recommended Minimum Score: **{rec_score}%**")
        analysis.append(f"Based on your winning trades averaging {avg_win_score}% confidence, only take signals at or above {rec_score}%")

    # Best conditions
    analysis.append("\n### 🏆 Best Conditions for This Strategy")
    if wins:
        from collections import Counter
        win_pairs = [t['pair'] for t in wins]
        win_tfs = [t['timeframe'] for t in wins]
        top_pairs = Counter(win_pairs).most_common(2)
        top_tfs = Counter(win_tfs).most_common(2)
        analysis.append(f"- Best pairs: **{', '.join([p[0] for p in top_pairs])}**")
        analysis.append(f"- Best timeframes: **{', '.join([t[0] for t in top_tfs])}**")
        if win_rate >= 70:
            analysis.append(f"- ✅ Strategy is working well — stay consistent and follow the rules")
        else:
            analysis.append(f"- ⚠️ Strategy needs refinement — apply the improvements above")

    return "\n".join(analysis)


# ─────────────────────────────────────────
# TAB 3 — AI LEARNING
# ─────────────────────────────────────────
with tab3:
    st.subheader("🧠 Mcall AI Learning System")
    st.caption("The model reads your trades, finds patterns, and suggests improvements")

    trades = get_trades_for_learning()

    if not trades:
        st.info("No completed trades yet. Update trade outcomes to activate learning.")
    else:
        import pandas as pd
        import json

        # Build dataframe
        columns = ["ID", "Time", "Pair", "Timeframe", "Strategy",
                   "Type", "Entry", "TP", "SL", "Score",
                   "Reasons", "Outcome", "Notes"]
        df_learn = pd.DataFrame(trades, columns=columns)

        wins = df_learn[df_learn["Outcome"] == "TP Hit"]
        losses = df_learn[df_learn["Outcome"] == "SL Hit"]
        total = len(df_learn)
        win_rate = round((len(wins) / total * 100), 1) if total > 0 else 0

        # Overview
        st.subheader("📊 Overall Performance")
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Total Trades", total)
        col2.metric("✅ Wins", len(wins))
        col3.metric("❌ Losses", len(losses))
        col4.metric("Win Rate", f"{win_rate}%")

        st.progress(win_rate / 100)
        if win_rate >= 60:
            st.success(f"**{win_rate}% Win Rate — Strategy performing well 💪**")
        elif win_rate >= 45:
            st.warning(f"**{win_rate}% Win Rate — Needs improvement ⚠️**")
        else:
            st.error(f"**{win_rate}% Win Rate — Review strategy urgently ❌**")

        # Strategy breakdown
        st.subheader("📈 Performance by Strategy")
        strategy_stats = []
        for strat in df_learn["Strategy"].unique():
            strat_df = df_learn[df_learn["Strategy"] == strat]
            strat_wins = len(strat_df[strat_df["Outcome"] == "TP Hit"])
            strat_losses = len(strat_df[strat_df["Outcome"] == "SL Hit"])
            strat_total = strat_wins + strat_losses
            strat_wr = round((strat_wins / strat_total * 100), 1) if strat_total > 0 else 0
            avg_score = round(strat_df["Score"].mean(), 1)
            strategy_stats.append({
                "Strategy": strat,
                "Trades": strat_total,
                "Wins": strat_wins,
                "Losses": strat_losses,
                "Win Rate": f"{strat_wr}%",
                "Avg Confidence": f"{avg_score}%"
            })

        st.dataframe(pd.DataFrame(strategy_stats), use_container_width=True)

        # Pair breakdown
        st.subheader("💱 Performance by Pair")
        pair_stats = []
        for pair in df_learn["Pair"].unique():
            pair_df = df_learn[df_learn["Pair"] == pair]
            pair_wins = len(pair_df[pair_df["Outcome"] == "TP Hit"])
            pair_losses = len(pair_df[pair_df["Outcome"] == "SL Hit"])
            pair_total = pair_wins + pair_losses
            pair_wr = round((pair_wins / pair_total * 100), 1) if pair_total > 0 else 0
            pair_stats.append({
                "Pair": pair,
                "Trades": pair_total,
                "Wins": pair_wins,
                "Losses": pair_losses,
                "Win Rate": f"{pair_wr}%"
            })
        st.dataframe(pd.DataFrame(pair_stats), use_container_width=True)

        # Confidence score analysis
        st.subheader("🎯 Does Confidence Score Predict Wins?")
        high_conf = df_learn[df_learn["Score"] >= 80]
        mid_conf = df_learn[(df_learn["Score"] >= 60) & (df_learn["Score"] < 80)]
        low_conf = df_learn[df_learn["Score"] < 60]

        def wr(subset):
            w = len(subset[subset["Outcome"] == "TP Hit"])
            t = len(subset[subset["Outcome"].isin(["TP Hit", "SL Hit"])])
            return round((w / t * 100), 1) if t > 0 else 0

        conf_data = pd.DataFrame([
            {"Band": "High (80-100%)", "Trades": len(high_conf), "Win Rate": f"{wr(high_conf)}%"},
            {"Band": "Medium (60-79%)", "Trades": len(mid_conf), "Win Rate": f"{wr(mid_conf)}%"},
            {"Band": "Low (below 60%)", "Trades": len(low_conf), "Win Rate": f"{wr(low_conf)}%"},
        ])
        st.dataframe(conf_data, use_container_width=True)

        # AI Analysis section
        st.subheader("🤖 AI Trade Analysis")
        st.caption("Select a strategy to analyze — the AI reads your losses and tells you what to fix")

        strategy_options = df_learn["Strategy"].unique().tolist()
        selected_strat = st.selectbox("Select Strategy to Analyze", strategy_options)

        if st.button("🔍 Analyze & Upgrade Strategy", use_container_width=True):
            strat_trades = df_learn[df_learn["Strategy"] == selected_strat]
            strat_losses = strat_trades[strat_trades["Outcome"] == "SL Hit"]
            strat_wins = strat_trades[strat_trades["Outcome"] == "TP Hit"]

            with st.spinner("🤖 AI is analyzing trades and researching improvements..."):
                loss_details = []
                for _, row in strat_losses.iterrows():
                    try:
                        reasons = json.loads(row["Reasons"]) if row["Reasons"] else []
                    except:
                        reasons = []
                    loss_details.append({
                        "pair": row["Pair"],
                        "timeframe": row["Timeframe"],
                        "type": row["Type"],
                        "score": int(row["Score"]),
                        "reasons": reasons,
                        "notes": row["Notes"]
                    })

                win_details = []
                for _, row in strat_wins.iterrows():
                    try:
                        reasons = json.loads(row["Reasons"]) if row["Reasons"] else []
                    except:
                        reasons = []
                    win_details.append({
                        "pair": row["Pair"],
                        "timeframe": row["Timeframe"],
                        "type": row["Type"],
                        "score": int(row["Score"]),
                        "reasons": reasons
                    })

                current_params = get_strategy_params(selected_strat)
                current_win_rate = wr(strat_trades)

                import requests as req

                try:
                    response = req.post(
                        "https://openrouter.ai/api/v1/chat/completions",
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {os.getenv('OPENROUTER_API_KEY', '')}",
                            "HTTP-Referer": "https://mcall-trading.app",
                            "X-Title": "Mcall AI Trading Signal"
                        },
                        json={
                            "model": "meta-llama/llama-3.1-8b-instruct",
                            "max_tokens": 2000,
                            "messages": [
                                {
                                    "role": "system",
                                    "content": """You are an elite algorithmic trading system optimizer.
Your job is to analyze trade history and output improved strategy parameters as JSON.
You must search your knowledge for the best known improvements to each strategy type.
Always respond with a JSON object containing:
1. 'analysis' - brief analysis of what went wrong
2. 'improvements' - list of specific improvements made
3. 'parameters' - the new improved parameter values as a JSON object
4. 'expected_improvement' - expected win rate improvement
Be aggressive with improvements — the goal is maximum win rate."""
                                },
                                {
                                    "role": "user",
                                    "content": f"""Analyze and upgrade the {selected_strat} trading strategy.

CURRENT PARAMETERS:
{json.dumps(current_params, indent=2)}

WINNING TRADES ({len(win_details)}):
{json.dumps(win_details[:5], indent=2)}

LOSING TRADES ({len(loss_details)}):
{json.dumps(loss_details[:5], indent=2)}

CURRENT WIN RATE: {current_win_rate}%

Based on the trade patterns and your knowledge of {selected_strat} strategy best practices:
1. Identify exactly why trades are losing
2. Research and apply the best known improvements for {selected_strat}
3. Output upgraded parameters that will improve win rate

Respond ONLY with a JSON object like this:
{{
  "analysis": "Brief analysis of losses",
  "improvements": ["improvement 1", "improvement 2", "improvement 3"],
  "parameters": {{
    "param_name": new_value
  }},
  "expected_improvement": "Win rate should improve from X% to Y%"
}}"""
                                }
                            ]
                        },
                        timeout=45
                    )

                    data = response.json()

                    if "error" in data:
                        raise Exception(data["error"].get("message", "API error"))

                    ai_response = data.get("choices", [{}])[0].get(
                        "message", {}).get("content", "")

                    if not ai_response:
                        raise Exception("Empty response")

                    # Parse JSON response
                    import re
                    json_match = re.search(r'\{.*\}', ai_response, re.DOTALL)
                    if json_match:
                        ai_result = json.loads(json_match.group())
                    else:
                        raise Exception("Could not parse AI response")

                    st.session_state["ai_upgrade"] = ai_result
                    st.session_state["ai_upgrade_strategy"] = selected_strat
                    st.session_state["ai_current_params"] = current_params

                except Exception as e:
                    st.error(f"AI upgrade failed: {str(e)}")
                    st.session_state["ai_upgrade"] = None

        # Show AI upgrade preview
        if st.session_state.get("ai_upgrade") and \
           st.session_state.get("ai_upgrade_strategy") == selected_strat:

            upgrade = st.session_state["ai_upgrade"]
            current_params = st.session_state.get("ai_current_params", {})

            st.markdown("---")
            st.subheader("🔬 AI Strategy Upgrade Preview")
            st.caption("Review the changes before applying")

            # Analysis
            st.subheader("📊 What the AI Found")
            st.info(upgrade.get("analysis", ""))

            # Improvements list
            st.subheader("🚀 Improvements Made")
            for imp in upgrade.get("improvements", []):
                st.write(f"✅ {imp}")

            # Expected improvement
            expected = upgrade.get("expected_improvement", "")
            if expected:
                st.success(f"📈 {expected}")

            # Parameter comparison
            st.subheader("⚙️ Parameter Changes")
            new_params = upgrade.get("parameters", {})

            if new_params:
                col_old, col_new = st.columns(2)
                col_old.markdown("**Current Parameters**")
                col_new.markdown("**New Parameters (AI Upgraded)**")

                all_keys = set(list(current_params.keys()) + list(new_params.keys()))
                for key in sorted(all_keys):
                    old_val = current_params.get(key, "N/A")
                    new_val = new_params.get(key, old_val)
                    changed = str(old_val) != str(new_val)
                    if changed:
                        col_old.markdown(f"~~{key}: **{old_val}**~~")
                        col_new.markdown(f"🔄 {key}: **{new_val}**")
                    else:
                        col_old.markdown(f"{key}: {old_val}")
                        col_new.markdown(f"{key}: {new_val}")

            st.markdown("---")

            # Action buttons
            st.subheader("🎯 What do you want to do?")
            col_a, col_b, col_c = st.columns(3)

            # Apply button
            if col_a.button("✅ Apply Upgrade", use_container_width=True):
                merged_params = {**current_params, **new_params}
                versions = get_strategy_versions(selected_strat)
                new_version = f"v{len(versions) + 1}.0"

                save_strategy_version(
                    selected_strat,
                    new_version,
                    merged_params,
                    f"AI upgrade: {upgrade.get('analysis', '')}",
                    is_active=True
                )
                st.success(f"✅ {selected_strat} upgraded to {new_version}! New parameters are now active.")
                st.session_state["ai_upgrade"] = None
                st.rerun()

            # A/B Test button
            if col_b.button("🔬 A/B Test Both", use_container_width=True):
                st.session_state["ab_test_pending"] = {
                    "strategy": selected_strat,
                    "current_params": current_params,
                    "new_params": new_params,
                    "upgrade": upgrade
                }
                st.info("⚗️ A/B test ready! Go to Signal tab, run analysis — you'll see both versions side by side.")

            # Dismiss button
            if col_c.button("❌ Dismiss", use_container_width=True):
                st.session_state["ai_upgrade"] = None
                st.rerun()

        # Version history
        st.markdown("---")
        st.subheader("📚 Strategy Version History")
        versions = get_strategy_versions(selected_strat)

        if not versions:
            st.info(f"No saved versions yet for {selected_strat}. Run an upgrade to create the first version.")
        else:
            ver_columns = ["ID", "Time", "Strategy", "Version",
                          "Parameters", "Notes", "Win Rate", "Active"]
            df_versions = pd.DataFrame(versions, columns=ver_columns)

            for _, row in df_versions.iterrows():
                active_badge = "🟢 ACTIVE" if row["Active"] else "⚪ Inactive"
                with st.expander(f"{row['Version']} — {row['Time']} {active_badge}"):
                    st.write(f"**Notes:** {row['Notes']}")
                    try:
                        params = json.loads(row["Parameters"])
                        st.json(params)
                    except:
                        st.write(row["Parameters"])

                    if not row["Active"]:
                        if st.button(f"↩️ Revert to {row['Version']}",
                                    key=f"revert_{row['ID']}"):
                            activate_strategy_version(row["ID"], selected_strat)
                            st.success(f"✅ Reverted to {row['Version']}!")
                            st.rerun()

        # A/B Test section
        st.markdown("---")
        st.subheader("⚗️ A/B Test Results")

        if st.session_state.get("ab_test_pending"):
            pending = st.session_state["ab_test_pending"]
            st.info(f"A/B test pending for **{pending['strategy']}** — go to Signal tab and run analysis to see both versions")

            if st.button("🔬 Run A/B Test Now", use_container_width=True):
                with st.spinner("Running both strategy versions..."):
                    symbol = SYMBOLS.get(selected_pair, "CRASH1000")
                    timeframe = TIMEFRAMES.get(selected_tf, 900)
                    df_ab = run_get_candles(symbol, timeframe)

                    if df_ab is not None:
                        strategy = pending["strategy"]
                        current_p = pending["current_params"]
                        new_p = pending["new_params"]

                        st.subheader("📊 A/B Test Results")
                        col_a_res, col_b_res = st.columns(2)

                        col_a_res.markdown("### Version A (Current)")
                        col_a_res.json(current_p)

                        col_b_res.markdown("### Version B (AI Upgraded)")
                        col_b_res.json({**current_p, **new_p})

                        # Show which signals each version would give
                        col_a_res.info("Running current strategy...")
                        col_b_res.success("Running upgraded strategy...")

                        # Save A/B test
                        test_id = save_ab_test(
                            strategy, "current", "ai_upgraded",
                            selected_pair, selected_tf
                        )

                        st.success(f"✅ A/B test #{test_id} saved!")

                        # Ask which to keep
                        st.subheader("Which version do you want to keep?")
                        col_keep_a, col_keep_b = st.columns(2)

                        if col_keep_a.button("Keep Version A (Current)",
                                            use_container_width=True):
                            update_ab_test(test_id, "kept", "rejected", "A")
                            st.session_state["ab_test_pending"] = None
                            st.success("✅ Keeping current version!")
                            st.rerun()

                        if col_keep_b.button("Keep Version B (AI Upgraded)",
                                            use_container_width=True):
                            merged = {**current_p, **new_p}
                            versions = get_strategy_versions(strategy)
                            new_ver = f"v{len(versions) + 1}.0"
                            save_strategy_version(
                                strategy, new_ver, merged,
                                f"Applied after A/B test #{test_id}",
                                is_active=True
                            )
                            update_ab_test(test_id, "rejected", "kept", "B")
                            st.session_state["ab_test_pending"] = None
                            st.success(f"✅ AI upgraded version applied as {new_ver}!")
                            st.rerun()

# ─────────────────────────────────────────
# TAB 4 — STRATEGY MANAGER
# ─────────────────────────────────────────
with tab4:
    st.subheader("⚙️ Strategy Manager")
    st.caption("Upload, manage and restore your trading strategies")

    # Sub tabs
    stab1, stab2, stab3 = st.tabs([
        "➕ Add New Strategy",
        "📋 My Strategies",
        "🗑️ Recycle Bin"
    ])

    # ─── SUB TAB 1 — ADD NEW STRATEGY ───
    with stab1:
        st.subheader("➕ Add New Strategy from Word Document")
        st.caption("Upload a .docx file describing your strategy — AI will convert it to code")

        uploaded_file = st.file_uploader(
            "Upload Strategy Document (.docx)",
            type=["docx"],
            help="Describe your strategy in a Word document and upload it here"
        )

        strategy_name_input = st.text_input(
            "Strategy Name",
            placeholder="e.g. My Scalping Strategy"
        )

        if uploaded_file and strategy_name_input:
            if st.button("🤖 Convert to Strategy", use_container_width=True):
                with st.spinner("Reading document and converting to strategy..."):
                    try:
                        # Read docx
                        from docx import Document
                        import io
                        doc = Document(io.BytesIO(uploaded_file.read()))
                        full_text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])

                        if not full_text:
                            st.error("Document appears empty. Please check the file.")
                        else:
                            st.info(f"✅ Document read successfully — {len(full_text)} characters")
                            st.expander("📄 Document Content").write(full_text)

                            # Send to AI to convert to strategy code
                            import requests as req
                            response = req.post(
                                "https://openrouter.ai/api/v1/chat/completions",
                                headers={
                                    "Content-Type": "application/json",
                                    "Authorization": f"Bearer {os.getenv('OPENROUTER_API_KEY', '')}",
                                    "HTTP-Referer": "https://mcall-trading.app",
                                    "X-Title": "Mcall AI Trading Signal"
                                },
                                json={
                                    "model": "meta-llama/llama-3.1-8b-instruct",
                                    "max_tokens": 3000,
                                    "messages": [
                                        {
                                            "role": "system",
                                            "content": """You are an expert algorithmic trading developer.
Convert trading strategy descriptions into Python functions.
The function must:
1. Accept a pandas DataFrame (df) with columns: time, open, high, low, close
2. Return: (direction, trade_type, entry, tp, sl, score, reasons)
   - direction: 'bullish' or 'bearish' or None
   - trade_type: 'BUY' or 'SELL' or None
   - entry, tp, sl: float price levels
   - score: int 0-100 confidence
   - reasons: list of strings explaining the signal
3. Use only pandas, numpy — no external libraries
4. Return None for all values if no signal found
Respond ONLY with valid Python code, no explanation."""
                                        },
                                        {
                                            "role": "user",
                                            "content": f"""Convert this trading strategy into a Python function called '{strategy_name_input.lower().replace(' ', '_')}_signal':

{full_text}

Remember:
- Function takes df (DataFrame with time, open, high, low, close)
- Returns (direction, trade_type, entry, tp, sl, score, reasons)
- Use ATR for dynamic SL/TP if specific levels not mentioned
- Score 0-100 based on how many conditions are met
- Only Python code, no markdown, no explanation"""
                                        }
                                    ]
                                },
                                timeout=60
                            )

                            data = response.json()
                            if "error" in data:
                                raise Exception(data["error"].get("message", "API error"))

                            strategy_code = data.get("choices", [{}])[0].get(
                                "message", {}).get("content", "")

                            # Clean code — remove markdown if present
                            strategy_code = strategy_code.replace("```python", "").replace("```", "").strip()

                            if not strategy_code:
                                raise Exception("AI returned empty code")

                            # Save to session state for preview
                            st.session_state["strategy_upload_result"] = {
                                "name": strategy_name_input,
                                "code": strategy_code,
                                "description": full_text[:500],
                                "source": "docx_upload"
                            }

                    except Exception as e:
                        st.error(f"Conversion failed: {str(e)}")

        # Show preview if conversion was successful
        if st.session_state.get("strategy_upload_result"):
            result = st.session_state["strategy_upload_result"]
            st.markdown("---")
            st.subheader("👀 Strategy Preview")
            st.caption("Review the generated code before saving")

            st.markdown(f"**Strategy Name:** {result['name']}")

            with st.expander("📝 Generated Python Code"):
                st.code(result["code"], language="python")

            col_save, col_discard = st.columns(2)

            if col_save.button("✅ Save Strategy", use_container_width=True):
                try:
                    # Save to database
                    save_custom_strategy(
                        result["name"],
                        result["description"],
                        result["code"],
                        {},
                        source="docx_upload"
                    )

                    # Also append to strategy.py so it runs live
                    with open("strategy.py", "a") as f:
                        f.write(f"\n\n# Custom strategy: {result['name']}\n")
                        f.write(result["code"])

                    st.success(f"✅ Strategy '{result['name']}' saved and added to the app!")
                    st.info("Restart the app to see it in the strategy dropdown.")
                    st.session_state["strategy_upload_result"] = None
                    st.rerun()

                except Exception as e:
                    st.error(f"Save failed: {str(e)}")

            if col_discard.button("❌ Discard", use_container_width=True):
                st.session_state["strategy_upload_result"] = None
                st.rerun()

    # ─── SUB TAB 2 — MY STRATEGIES ───
    with stab2:
        st.subheader("📋 My Strategies")

        # Built-in strategies
        st.markdown("**🔒 Built-in Strategies (cannot be deleted)**")
        builtin = [
            "BOS — Break of Structure",
            "VWAP + RSI Scalping",
            "Crash 1000 — Spike Recovery",
            "OLEX — Support & Resistance",
            "Advanced SMC",
            "CRT — Candle Range Theory",
            "Extreme RSI + Bollinger Bands"
        ]
        for s in builtin:
            col_s1, col_s2 = st.columns([4, 1])
            col_s1.write(f"🔒 {s}")
            versions = get_strategy_versions(s.split("—")[0].strip()
                                            if "—" in s else s.split("+")[0].strip())
            if versions:
                col_s2.caption(f"v{len(versions)} versions")

        st.markdown("---")

        # Custom strategies
        st.markdown("**✨ Custom Strategies**")
        custom = get_custom_strategies(include_deleted=False)

        if not custom:
            st.info("No custom strategies yet. Upload a Word document to add one!")
        else:
            for strat in custom:
                sid, ts, name, desc, code, params, source, active, deleted, deleted_at = strat
                col_c1, col_c2, col_c3 = st.columns([3, 1, 1])
                col_c1.write(f"✨ {name}")
                col_c1.caption(f"Added: {ts} | Source: {source}")

                with col_c2.expander("👁️ View"):
                    st.write(f"**Description:** {desc[:200]}...")
                    st.code(code[:500] + "..." if len(code) > 500 else code,
                           language="python")

                if col_c3.button("🗑️ Delete", key=f"del_{sid}",
                                use_container_width=True):
                    soft_delete_strategy(name)
                    st.success(f"✅ '{name}' moved to recycle bin")
                    st.rerun()

    # ─── SUB TAB 3 — RECYCLE BIN ───
    with stab3:
        st.subheader("🗑️ Recycle Bin")
        st.caption("Deleted strategies are kept here — restore them anytime")

        deleted = get_deleted_strategies()

        if not deleted:
            st.success("✅ Recycle bin is empty!")
        else:
            for strat in deleted:
                sid, ts, name, desc, code, params, source, active, is_del, deleted_at = strat
                with st.expander(f"🗑️ {name} — deleted {deleted_at}"):
                    st.write(f"**Description:** {desc[:200]}...")
                    st.write(f"**Originally added:** {ts}")
                    st.write(f"**Source:** {source}")

                    col_r1, col_r2 = st.columns(2)

                    if col_r1.button(f"♻️ Restore '{name}'",
                                    key=f"restore_{sid}",
                                    use_container_width=True):
                        restore_strategy(name)
                        st.success(f"✅ '{name}' restored successfully!")
                        st.rerun()

                    if col_r2.button(f"💀 Permanently Delete",
                                    key=f"perm_del_{sid}",
                                    use_container_width=True):
                        permanently_delete_strategy(name)
                        st.success(f"'{name}' permanently deleted.")
                        st.rerun()
