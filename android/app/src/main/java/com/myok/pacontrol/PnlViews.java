package com.myok.pacontrol;

import android.app.AlertDialog;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

public class PnlViews {
    public static void appendEmbedded(MainActivity a, LinearLayout c, JSONObject rep) {
        if (rep == null || (!rep.optBoolean("available", false) && rep.optJSONObject("totals") == null)) {
            LinearLayout card = Ui.card(a);
            card.addView(Ui.section(a, "盈亏统计"));
            card.addView(Ui.text(a, "暂无盈亏数据", 12, Ui.MUTED, false));
            c.addView(card);
            return;
        }
        addExtraStats(a, c, rep);
        addCharts(a, c, rep);
        addPerSymbolList(a, c, rep);
        addEventsList(a, c, rep);
        addResetButton(a, c, rep);
    }

    private static void addExtraStats(MainActivity a, LinearLayout c, JSONObject rep) {
        JSONObject totals = rep.optJSONObject("totals");
        if (totals == null) totals = new JSONObject();
        double maxDd = Pages.dbl(totals, "max_drawdown", 0);
        double avgWin = Pages.dbl(totals, "avg_win", 0);
        double avgLoss = Pages.dbl(totals, "avg_loss", 0);
        JSONObject baseline = rep.optJSONObject("baseline");
        String baseNote = baseline != null && !baseline.optString("reset_at", "").isEmpty()
                ? " · 统计起点 " + baseline.optString("reset_at", "") : "";
        LinearLayout main = Ui.card(a);
        main.addView(Ui.section(a, "盈亏统计" + baseNote));
        String[][] cells = {
                {"最大回撤", Pages.fmtSigned(maxDd)},
                {"平仓事件", String.valueOf(totals.optInt("events", 0)) + " 笔"},
                {"胜率", totals.has("win_rate") ? String.format(Locale.US, "%.1f%%", Pages.dbl(totals, "win_rate", 0)) : "—"},
                {"均盈", Pages.fmtSigned(avgWin)},
                {"均亏", Pages.fmtSigned(avgLoss)},
                {"盈亏比", totals.has("profit_factor") ? String.format(Locale.US, "%.2f", Pages.dbl(totals, "profit_factor", 0)) : "—"},
        };
        Pages.gridFields(a, main, cells, new int[]{
                Pages.tone(maxDd), 0, 0,
                Pages.tone(avgWin), Pages.tone(avgLoss), 0,
        });
        c.addView(main);
    }

    private static void addCharts(MainActivity a, LinearLayout c, JSONObject rep) {
        LinearLayout symChartCard = Ui.card(a);
        symChartCard.addView(Ui.section(a, "各币种盈亏（已实现+浮动，USDT）"));
        JSONArray per = rep.optJSONArray("per_symbol");
        List<Float> symVals = new ArrayList<>();
        List<String> symLabels = new ArrayList<>();
        if (per != null) for (int i = 0; i < per.length(); i++) {
            JSONObject r = per.optJSONObject(i);
            if (r == null) continue;
            symVals.add((float) r.optDouble("total", 0));
            symLabels.add(Pages.shortSym(r.optString("symbol", "")));
        }
        if (symVals.isEmpty()) {
            symChartCard.addView(Ui.text(a, "暂无币种数据", 12, Ui.MUTED, false));
        } else {
            ChartViews.BarChart symChart = new ChartViews.BarChart(a, symVals, symLabels, true);
            symChartCard.addView(symChart, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 145)));
        }
        c.addView(symChartCard);

        LinearLayout curveCard = Ui.card(a);
        curveCard.addView(Ui.section(a, "累计已实现盈亏曲线（USDT）"));
        JSONArray curve = rep.optJSONArray("curve");
        List<Float> curveVals = new ArrayList<>();
        if (curve != null) for (int i = 0; i < curve.length(); i++) {
            JSONObject pt = curve.optJSONObject(i);
            if (pt != null) curveVals.add((float) pt.optDouble("cum", 0));
        }
        ChartViews.LineChart lineChart = new ChartViews.LineChart(a, curveVals);
        curveCard.addView(lineChart, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 150)));
        c.addView(curveCard);

        LinearLayout dailyCard = Ui.card(a);
        dailyCard.addView(Ui.section(a, "每日已实现盈亏（USDT）"));
        JSONArray daily = rep.optJSONArray("daily");
        List<Float> dailyVals = new ArrayList<>();
        List<String> dailyLabels = new ArrayList<>();
        if (daily != null) for (int i = 0; i < daily.length(); i++) {
            JSONObject d = daily.optJSONObject(i);
            if (d == null) continue;
            dailyVals.add((float) d.optDouble("pnl", 0));
            dailyLabels.add(d.optString("day", ""));
        }
        if (dailyVals.isEmpty()) {
            dailyCard.addView(Ui.text(a, "暂无每日盈亏数据", 12, Ui.MUTED, false));
        } else {
            ChartViews.BarChart dailyChart = new ChartViews.BarChart(a, dailyVals, dailyLabels);
            dailyCard.addView(dailyChart, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 120)));
        }
        c.addView(dailyCard);

        LinearLayout evChartCard = Ui.card(a);
        evChartCard.addView(Ui.section(a, "每笔平仓事件盈亏（USDT）"));
        JSONArray evs = rep.optJSONArray("events");
        int en = evs == null ? 0 : evs.length();
        List<Float> evVals = new ArrayList<>();
        List<String> evLabels = new ArrayList<>();
        if (evs != null) for (int i = 0; i < en; i++) {
            JSONObject e = evs.optJSONObject(i);
            if (e == null) continue;
            evVals.add((float) e.optDouble("pnl", 0));
            evLabels.add(e.optString("symbol_short", e.optString("symbol", "")));
        }
        if (evVals.isEmpty()) {
            evChartCard.addView(Ui.text(a, "暂无平仓事件", 12, Ui.MUTED, false));
        } else {
            ChartViews.BarChart evChart = new ChartViews.BarChart(a, evVals, evLabels);
            evChartCard.addView(evChart, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 125)));
        }
        c.addView(evChartCard);
    }

    private static void addPerSymbolList(MainActivity a, LinearLayout c, JSONObject rep) {
        LinearLayout perCard = Ui.card(a);
        perCard.addView(Ui.section(a, "各币种表现明细"));
        JSONArray per = rep.optJSONArray("per_symbol");
        if (per == null || per.length() == 0) {
            perCard.addView(Ui.text(a, "暂无", 12, Ui.MUTED, false));
        } else {
            LinearLayout list = Ui.v(a);
            for (int i = 0; i < per.length(); i++) {
                JSONObject r = per.optJSONObject(i);
                if (r == null) continue;
                String sym = r.optString("symbol", "");
                double tot = Pages.dbl(r, "total", 0);
                LinearLayout box = Ui.v(a);
                box.setPadding(0, Ui.dp(a, 5), 0, Ui.dp(a, 5));
                LinearLayout row = Ui.h(a);
                row.addView(Ui.text(a, sym, 12, Ui.TEXT, true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.2f));
                row.addView(Ui.text(a, Pages.fmtSigned(Pages.dbl(r, "realized", 0)), 11, Pages.tone(Pages.dbl(r, "realized", 0)), false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                row.addView(Ui.text(a, Pages.fmtSigned(tot), 12, Pages.tone(tot), true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                row.addView(Ui.text(a, r.has("win_rate") && !r.isNull("win_rate") ? String.format(Locale.US, "%.0f%%", Pages.dbl(r, "win_rate", 0)) : "—", 11, Ui.MUTED, false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.7f));
                box.addView(row);
                double openQty = Pages.dbl(r, "open_qty", 0);
                String detail = "浮动 " + Pages.fmtSigned(Pages.dbl(r, "unrealized", 0))
                        + " · 事件 " + r.optInt("events", 0)
                        + " · 均盈 " + Pages.fmtSigned(Pages.dbl(r, "avg_win", 0))
                        + " · 均亏 " + Pages.fmtSigned(Pages.dbl(r, "avg_loss", 0))
                        + (openQty != 0 ? (" · 持仓 " + (openQty > 0 ? "多" : "空") + Math.abs(openQty)) : "");
                box.addView(Ui.text(a, detail, 9, Ui.MUTED, false));
                list.addView(box);
            }
            perCard.addView(Pages.scrollableList(a, list, 180));
        }
        c.addView(perCard);
    }

    private static void addEventsList(MainActivity a, LinearLayout c, JSONObject rep) {
        LinearLayout evCard = Ui.card(a);
        JSONArray evs = rep.optJSONArray("events");
        int en = evs == null ? 0 : evs.length();
        evCard.addView(Ui.section(a, "每笔平仓事件明细 · " + en));
        if (en == 0) {
            evCard.addView(Ui.text(a, "暂无事件", 12, Ui.MUTED, false));
        } else {
            LinearLayout list = Ui.v(a);
            for (int i = Math.max(0, en - 30); i < en; i++) {
                JSONObject e = evs.optJSONObject(i);
                if (e == null) continue;
                double pnl = Pages.dbl(e, "pnl", 0);
                LinearLayout row = Ui.h(a);
                row.setPadding(0, Ui.dp(a, 3), 0, Ui.dp(a, 3));
                row.addView(Ui.text(a, e.optString("time_str", ""), 10, Ui.MUTED, false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f));
                row.addView(Ui.text(a, e.optString("symbol_short", e.optString("symbol", "")), 11, Ui.TEXT, false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f));
                row.addView(Ui.text(a, Pages.fmtSigned(pnl), 11, Pages.tone(pnl), true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f));
                list.addView(row);
            }
            evCard.addView(Pages.scrollableList(a, list, 180));
        }
        c.addView(evCard);
    }

    private static void addResetButton(MainActivity a, LinearLayout c, JSONObject rep) {
        JSONObject seInfo = rep.optJSONObject("self_evolving");
        final String seSummary = seInfo != null ? seInfo.optString("summary", "") : "";
        String resetMsgBase = "输入期初权益 / 投入本金（USDT），会把该值作为期初权益并同步投入本金，本期盈亏从 0 开始重新统计。实盘不删除币安历史；模拟盘会重置模拟账户；AI 成本从当前值重新累计。";
        final String resetMsg = seSummary.isEmpty() ? resetMsgBase
                : resetMsgBase + "\n\n当前 SE 市场：" + seSummary
                + "\n勾选重置后可在下方逐币种选择同步周期（已有则保留，缺失则添加）。";
        Button resetBtn = Ui.btn(a, "重置盈亏记录（可设期初权益）", 2);
        resetBtn.setOnClickListener(v -> {
            final EditText baseInput = Ui.numberInput(a, "输入期初权益/投入本金，如 500", "500");
            final Switch resetSe = Ui.switchView(a, "同时重置 Self-Evolving（重启并按下方选择同步）", false);
            LinearLayout wrap = Ui.v(a);
            int pad = Ui.dp(a, 8);
            wrap.setPadding(pad, 0, pad, 0);
            wrap.addView(baseInput);
            wrap.addView(resetSe);
            wrap.addView(Ui.text(a, "勾选会归档 SE 当前局、清空桥接并重启；不会平掉交易所持仓/挂单。", 10, Ui.MUTED, false));
            final List<String> tfOptions = Arrays.asList("1m", "5m", "15m", "30m", "1h", "4h");
            final List<String> seSyms = new ArrayList<>();
            final List<Switch> seSwitches = new ArrayList<>();
            final List<Spinner> seSpinners = new ArrayList<>();
            if (seInfo != null) {
                wrap.addView(Ui.text(a, "白名单币种同步（勾选并选择周期；已有保留，缺失添加）：", 10, Ui.MUTED, true));
                JSONArray wl = seInfo.optJSONArray("whitelist");
                JSONArray mk = seInfo.optJSONArray("markets");
                String defaultTf = seInfo.optString("timeframe", "15m");
                int wn = wl == null ? 0 : wl.length();
                for (int i = 0; i < wn; i++) {
                    String sym = wl.optString(i, "").trim().toUpperCase(Locale.US);
                    if (sym.isEmpty()) continue;
                    String curTf = defaultTf;
                    if (mk != null) {
                        for (int j = 0; j < mk.length(); j++) {
                            JSONObject m = mk.optJSONObject(j);
                            if (m == null) continue;
                            if (sym.equals(m.optString("symbol", "").toUpperCase(Locale.US))) {
                                curTf = m.optString("interval", defaultTf);
                                break;
                            }
                        }
                    }
                    LinearLayout row = Ui.h(a);
                    Switch sw = Ui.switchView(a, sym, true);
                    row.addView(sw, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.4f));
                    Spinner sp = Ui.spinner(a, tfOptions);
                    int idx = tfOptions.indexOf(curTf);
                    if (idx < 0) idx = tfOptions.indexOf(defaultTf);
                    if (idx < 0) idx = tfOptions.indexOf("15m");
                    sp.setSelection(Math.max(0, idx));
                    row.addView(sp, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                    wrap.addView(row);
                    seSyms.add(sym);
                    seSwitches.add(sw);
                    seSpinners.add(sp);
                }
            }
            ScrollView scroll = new ScrollView(a);
            scroll.addView(wrap);
            new AlertDialog.Builder(a)
                    .setTitle("重置盈亏记录")
                    .setMessage(resetMsg)
                    .setView(scroll)
                    .setNegativeButton("取消", null)
                    .setPositiveButton("确认重置", (d, w) -> {
                        double val;
                        try {
                            val = Double.parseDouble(baseInput.getText().toString().trim());
                        } catch (Exception ex) {
                            a.toast("期初权益格式不正确");
                            return;
                        }
                        if (val <= 0) {
                            a.toast("期初权益必须大于 0");
                            return;
                        }
                        JSONObject body = new JSONObject();
                        try {
                            body.put("principal_usdt", val);
                            body.put("equity_baseline", val);
                            body.put("reset_self_evolving", resetSe.isChecked());
                            body.put("confirm", true);
                            if (resetSe.isChecked()) {
                                JSONArray seSel = new JSONArray();
                                for (int i = 0; i < seSyms.size(); i++) {
                                    if (!seSwitches.get(i).isChecked()) continue;
                                    int pos = seSpinners.get(i).getSelectedItemPosition();
                                    JSONObject o = new JSONObject();
                                    o.put("symbol", seSyms.get(i));
                                    o.put("interval", tfOptions.get(Math.max(0, pos)));
                                    seSel.put(o);
                                }
                                body.put("self_evolving_markets", seSel);
                            }
                        } catch (Exception ignored) {
                        }
                        a.apiPost("/api/pnl/reset", body, new ApiClient.Callback() {
                            @Override public void onSuccess(JSONObject data) {
                                boolean ok = data.optBoolean("ok", true);
                                String msg = data.optString("message", data.optString("error", ok ? "盈亏记录已重置" : "重置失败"));
                                if (!ok) {
                                    new AlertDialog.Builder(a).setTitle("操作失败").setMessage(msg)
                                            .setPositiveButton("知道了", null).show();
                                    return;
                                }
                                new AlertDialog.Builder(a).setTitle("重置完成").setMessage(msg)
                                        .setPositiveButton("知道了", (dd, ww) -> a.refreshTab(true)).show();
                            }
                            @Override public void onError(String error) {
                                new AlertDialog.Builder(a).setTitle("操作失败").setMessage(error)
                                        .setPositiveButton("知道了", null).show();
                            }
                        });
                    })
                    .show();
        });
        LinearLayout.LayoutParams rlp = Ui.matchParams(a, 8);
        rlp.topMargin = Ui.dp(a, 8);
        c.addView(resetBtn, rlp);
    }
}
