package com.myok.pacontrol;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Typeface;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

public class Pages {
    static class MaxHeightScrollView extends ScrollView {
        private final int maxHeight;

        MaxHeightScrollView(Context context, int maxHeight) {
            super(context);
            this.maxHeight = maxHeight;
            setVerticalScrollBarEnabled(true);
            setScrollbarFadingEnabled(false);
            setFillViewport(false);
        }

        @Override
        protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
            int capped = MeasureSpec.makeMeasureSpec(maxHeight, MeasureSpec.AT_MOST);
            super.onMeasure(widthMeasureSpec, capped);
            if (getMeasuredHeight() > maxHeight) {
                setMeasuredDimension(getMeasuredWidth(), maxHeight);
            }
        }
    }

    static ScrollView scrollableList(MainActivity a, LinearLayout list, int maxHeightDp) {
        MaxHeightScrollView sv = new MaxHeightScrollView(a, Ui.dp(a, maxHeightDp));
        sv.setLayoutParams(new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        list.setLayoutParams(new ScrollView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        sv.addView(list);
        return sv;
    }

    public static double dbl(JSONObject o, String key, double def) {
        if (o == null) return def;
        Object v = o.opt(key);
        if (v instanceof Number) return ((Number) v).doubleValue();
        try {
            return Double.parseDouble(String.valueOf(v));
        } catch (Exception e) {
            return def;
        }
    }

    public static String fmtSigned(double v) {
        return (v >= 0 ? "+" : "") + String.format(Locale.US, "%.2f", v);
    }

    public static String money(double v) {
        return String.format(Locale.US, "%.2f", v);
    }

    public static String shortSym(String s) {
        if (s == null) return "";
        return s.replace("USDT", "");
    }

    public static int tone(double v) {
        return v >= 0 ? Ui.GREEN : Ui.RED;
    }

    static String fmtNum(double v) {
        if (v == 0) return "0";
        double a = Math.abs(v);
        int decimals = a >= 100 ? 2 : (a >= 1 ? 4 : 6);
        String s = String.format(Locale.US, "%." + decimals + "f", v);
        if (s.contains(".")) s = s.replaceAll("0+$", "").replaceAll("\\.$", "");
        return s;
    }

    static String orderTypeCn(String type, boolean reduce) {
        String t = type == null ? "" : type.toUpperCase(Locale.US);
        if (t.startsWith("TAKE_PROFIT")) return "止盈";
        if (t.startsWith("STOP")) return reduce ? "止损" : "突破单";
        if (t.equals("LIMIT")) return "限价";
        if (t.equals("MARKET")) return "市价";
        return t.isEmpty() ? "委托" : type;
    }

    static int orderTypeColor(String type, boolean reduce) {
        String t = type == null ? "" : type.toUpperCase(Locale.US);
        if (t.startsWith("TAKE_PROFIT")) return Ui.GREEN;
        if (t.startsWith("STOP")) return reduce ? Ui.RED : Ui.BLUE_TEXT;
        if (t.equals("LIMIT")) return Ui.YELLOW;
        if (t.equals("MARKET")) return Ui.BLUE_TEXT;
        return Ui.TEXT;
    }

    static void appendColored(SpannableStringBuilder sb, String text, int color, boolean bold) {
        int start = sb.length();
        sb.append(text);
        int end = sb.length();
        if (end <= start) return;
        sb.setSpan(new ForegroundColorSpan(color), start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (bold) sb.setSpan(new StyleSpan(Typeface.BOLD), start, end, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
    }

    static CharSequence positionDetail(JSONObject p) {
        SpannableStringBuilder sb = new SpannableStringBuilder();
        appendColored(sb, "数量 ", Ui.MUTED, false);
        appendColored(sb, fmtNum(p.optDouble("qty", 0)), Ui.TEXT, true);
        appendColored(sb, " · 开 ", Ui.MUTED, false);
        appendColored(sb, fmtNum(p.optDouble("entry", 0)), Ui.YELLOW, true);
        appendColored(sb, " → 标 ", Ui.MUTED, false);
        appendColored(sb, fmtNum(p.optDouble("mark", 0)), Ui.BLUE_TEXT, true);
        return sb;
    }

    static CharSequence orderDetail(JSONObject o) {
        String sym = o.optString("symbol", "");
        String type = o.optString("type", "");
        boolean reduce = o.optBoolean("reduce", false);
        String side = o.optString("side", "");
        String priceRaw = o.optString("price", "");
        String price = priceRaw;
        try {
            price = fmtNum(Double.parseDouble(priceRaw));
        } catch (Exception ignored) {
        }
        String qtyRaw = o.optString("qty", "");
        String qty = qtyRaw;
        try {
            double qv = Double.parseDouble(qtyRaw);
            qty = qv <= 0 ? "全部" : fmtNum(qv);
        } catch (Exception ignored) {
        }
        SpannableStringBuilder sb = new SpannableStringBuilder();
        appendColored(sb, sym + "  ", Ui.TEXT, true);
        appendColored(sb, orderTypeCn(type, reduce), orderTypeColor(type, reduce), true);
        appendColored(sb, " " + side + " ", Ui.TEXT, false);
        appendColored(sb, price, Ui.TEXT, true);
        appendColored(sb, " × " + qty, Ui.TEXT, true);
        return sb;
    }

    public static void toastCb(MainActivity a, Runnable after) {
        return;
    }

    public static ApiClient.Callback actionCb(MainActivity a, String okFallback, Runnable after) {
        return new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                boolean ok = data.optBoolean("ok", true);
                String msg = data.optString("message", data.optString("error", okFallback));
                if (!ok) {
                    new AlertDialog.Builder(a).setTitle("操作失败").setMessage(msg)
                            .setPositiveButton("知道了", null).show();
                    return;
                }
                a.toast(msg);
                if (after != null) after.run();
            }
            @Override public void onError(String error) {
                new AlertDialog.Builder(a).setTitle("操作失败").setMessage(error)
                        .setPositiveButton("知道了", null).show();
            }
        };
    }

    public static void postAction(MainActivity a, String path, JSONObject body, String okFallback, Runnable after) {
        try {
            body.put("confirm", true);
        } catch (Exception ignored) {
        }
        a.apiPost(path, body, actionCb(a, okFallback, after));
    }

    public static void gridFields(MainActivity a, LinearLayout parent, String[][] items, int[] tones) {
        for (int i = 0; i < items.length; i += 2) {
            LinearLayout row = Ui.h(a);
            LinearLayout f1 = Ui.field(a, items[i][0], items[i][1], tones != null && i < tones.length ? tones[i] : null);
            row.addView(f1);
            if (i + 1 < items.length) {
                LinearLayout f2 = Ui.field(a, items[i + 1][0], items[i + 1][1], tones != null && i + 1 < tones.length ? tones[i + 1] : null);
                row.addView(f2);
            } else {
                LinearLayout pad = Ui.v(a);
                pad.setLayoutParams(new LinearLayout.LayoutParams(0, 1, 1f));
                row.addView(pad);
            }
            parent.addView(row);
        }
    }

    public static void showHome(MainActivity a, LinearLayout c, JSONObject data, JSONObject pnlRep) {
        JSONObject acc = data.optJSONObject("account");
        if (acc == null) acc = new JSONObject();
        String mode = data.optString("mode", "模拟盘");
        LinearLayout head = Ui.h(a);
        head.addView(Ui.text(a, mode, 12, Ui.GREEN, true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        TextView ts = Ui.text(a, data.optString("ts", ""), 10, Ui.DIM, false);
        head.addView(ts);
        c.addView(head);

        LinearLayout main = Ui.card(a);
        main.addView(Ui.label(a, "总权益 (USDT · 系统口径)"));
        main.addView(Ui.text(a, money(dbl(acc, "equity", 0)), 26, Ui.TEXT, true));
        double pnl = dbl(acc, "trade_pnl", 0);
        double ret = dbl(data, "return_pct", 0);
        main.addView(Ui.text(a, "交易盈亏 " + fmtSigned(pnl) + "　收益率 " + fmtSigned(ret) + "%", 11, tone(pnl), true));
        double principal = dbl(acc, "principal", 0);
        boolean hasEqb = data.has("equity_baseline") && !data.isNull("equity_baseline");
        double eqb = hasEqb ? dbl(data, "equity_baseline", 0) : 0;
        boolean hasPeriod = data.has("period_pnl_usdt") && !data.isNull("period_pnl_usdt");
        double periodPnl = hasPeriod ? dbl(data, "period_pnl_usdt", 0) : 0;
        String baseTxt = "投入本金 " + money(principal) + " U"
                + (eqb > 0 ? "　期初权益 " + money(eqb) + " U" : "")
                + "　本期盈亏 " + (hasPeriod ? fmtSigned(periodPnl) + " U" : "—");
        main.addView(Ui.text(a, baseTxt, 11, hasPeriod ? tone(periodPnl) : Ui.MUTED, true));
        c.addView(main);

        JSONObject cost = data.optJSONObject("cost");
        if (cost == null) cost = new JSONObject();
        double periodCostCny = dbl(cost, "total_cost_cny", 0);
        double periodCostUsdt = dbl(cost, "total_cost_usdt", 0);
        double allCostCny = cost.has("all_total_cost_cny") ? dbl(cost, "all_total_cost_cny", 0) : periodCostCny;
        double allCostUsdt = cost.has("all_total_cost_usdt") ? dbl(cost, "all_total_cost_usdt", 0) : periodCostUsdt;
        boolean hasPeriodNet = data.has("period_net_profit_usdt") && !data.isNull("period_net_profit_usdt");
        double periodNet = hasPeriodNet ? dbl(data, "period_net_profit_usdt", 0)
                : (hasPeriod ? periodPnl - periodCostUsdt : dbl(data, "net_profit_usdt", 0));
        int[] tones = {
                tone(dbl(acc, "unrealized", 0)), tone(dbl(data, "net_profit_usdt", 0)), 0, 0,
                tone(dbl(acc, "realized", 0)),
                (hasPeriod || hasPeriodNet) ? tone(periodNet) : 0
        };
        gridFields(a, c,
                new String[][]{
                        {"浮动盈亏", fmtSigned(dbl(acc, "unrealized", 0))},
                        {"扣成本净利", fmtSigned(dbl(data, "net_profit_usdt", 0)) + " U"},
                        {"AI成本(累计)", "¥" + money(allCostCny) + " ≈ " + money(allCostUsdt) + " U"},
                        {"本期AI成本", "¥" + money(periodCostCny) + " ≈ " + money(periodCostUsdt) + " U"},
                        {"已实现", fmtSigned(dbl(acc, "realized", 0))},
                        {"本期净盈亏(扣AI成本)", (hasPeriod || hasPeriodNet) ? fmtSigned(periodNet) + " U" : "—"},
                }, tones);

        LinearLayout posCard = Ui.card(a);
        JSONArray positions = data.optJSONArray("positions");
        int pn = positions == null ? 0 : positions.length();
        posCard.addView(Ui.section(a, "当前持仓 · " + pn));
        if (pn == 0) posCard.addView(Ui.text(a, "暂无持仓", 12, Ui.MUTED, false));
        LinearLayout posList = Ui.v(a);
        for (int i = 0; i < pn; i++) {
            JSONObject p = positions.optJSONObject(i);
            if (p == null) continue;
            String sym = p.optString("symbol", "");
            double upnl = dbl(p, "upnl", 0);
            LinearLayout row = Ui.h(a);
            LinearLayout left = Ui.v(a);
            LinearLayout nameRow = Ui.h(a);
            nameRow.addView(Ui.text(a, sym, 13, Ui.TEXT, true));
            TextView side = Ui.text(a, " " + p.optString("side", "") + " " + p.optInt("leverage", 0) + "x ", 10, Ui.GREEN, true);
            side.setBackground(Ui.bg(Ui.CARD2, 4, 0));
            side.setPadding(Ui.dp(a, 4), Ui.dp(a, 1), Ui.dp(a, 4), Ui.dp(a, 1));
            nameRow.addView(side);
            left.addView(nameRow);
            TextView posDetail = Ui.text(a, "", 11, Ui.TEXT, false);
            posDetail.setText(positionDetail(p));
            left.addView(posDetail);
            row.addView(left, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            row.addView(Ui.text(a, fmtSigned(upnl), 13, tone(upnl), true));
            Button close = Ui.btn(a, "平仓", 2);
            LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            blp.leftMargin = Ui.dp(a, 6);
            close.setOnClickListener(v -> a.confirm("确认平仓", "将撤销 " + sym + " 全部挂单并以市价平掉该持仓，确定吗？", () -> {
                JSONObject body = new JSONObject();
                try {
                    body.put("symbol", sym);
                } catch (Exception ignored) {
                }
                postAction(a, "/api/position/close", body, "已提交平仓", () -> a.refreshTab(false));
            }));
            row.addView(close, blp);
            row.setPadding(0, Ui.dp(a, 4), 0, Ui.dp(a, 4));
            posList.addView(row);
        }
        if (pn > 0) posCard.addView(scrollableList(a, posList, 180));
        c.addView(posCard);

        LinearLayout ordCard = Ui.card(a);
        JSONArray orders = data.optJSONArray("orders");
        int on = orders == null ? 0 : orders.length();
        ordCard.addView(Ui.section(a, "当前挂单 · " + on));
        if (on == 0) ordCard.addView(Ui.text(a, "暂无挂单", 12, Ui.MUTED, false));
        LinearLayout ordList = Ui.v(a);
        for (int i = 0; i < on; i++) {
            JSONObject o = orders.optJSONObject(i);
            if (o == null) continue;
            String sym = o.optString("symbol", "");
            long oid = o.optLong("order_id", 0);
            LinearLayout row = Ui.h(a);
            TextView tv = Ui.text(a, "", 11, Ui.TEXT, false);
            tv.setText(orderDetail(o));
            row.addView(tv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            if (oid > 0) {
                Button cancel = Ui.btn(a, "撤单", 0);
                cancel.setOnClickListener(v -> a.confirm("确认撤单", "确定撤销 " + sym + " 委托 #" + oid + " 吗？", () -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("symbol", sym);
                        body.put("order_id", oid);
                    } catch (Exception ignored) {
                    }
                    postAction(a, "/api/order/cancel", body, "已撤单", () -> a.refreshTab(false));
                }));
                row.addView(cancel);
            }
            row.setPadding(0, Ui.dp(a, 3), 0, Ui.dp(a, 3));
            ordList.addView(row);
        }
        if (on > 0) ordCard.addView(scrollableList(a, ordList, 160));
        c.addView(ordCard);
        PnlViews.appendEmbedded(a, c, pnlRep);
    }

    public static void showTrade(MainActivity a, LinearLayout c, JSONObject data) {
        JSONObject trading = data.optJSONObject("trading");
        if (trading == null) trading = new JSONObject();
        List<String> symbols = new ArrayList<>();
        for (String s : trading.optString("symbols", "BTCUSDT,ETHUSDT").split(",")) {
            if (!s.trim().isEmpty()) symbols.add(s.trim().toUpperCase());
        }
        if (symbols.isEmpty()) symbols.add("BTCUSDT");

        LinearLayout form = Ui.card(a);
        form.addView(Ui.section(a, "手动开仓"));
        form.addView(Ui.label(a, "品种（白名单）"));
        Spinner symSpin = Ui.spinner(a, symbols);
        form.addView(symSpin);
        final String[] direction = {"做多"};
        final String[] orderType = {"市价单"};
        LinearLayout dirRow = Ui.h(a);
        Button longBtn = Ui.btn(a, "做多", 1);
        Button shortBtn = Ui.btn(a, "做空", 0);
        longBtn.setOnClickListener(v -> { direction[0] = "做多"; longBtn.setBackground(Ui.bg(Ui.BLUE, 7, 0)); longBtn.setTextColor(0xFFFFFFFF); shortBtn.setBackground(Ui.bg(Ui.CARD2, 7, Ui.LINE)); shortBtn.setTextColor(Ui.TEXT); });
        shortBtn.setOnClickListener(v -> { direction[0] = "做空"; shortBtn.setBackground(Ui.bg(Ui.BLUE, 7, 0)); shortBtn.setTextColor(0xFFFFFFFF); longBtn.setBackground(Ui.bg(Ui.CARD2, 7, Ui.LINE)); longBtn.setTextColor(Ui.TEXT); });
        LinearLayout.LayoutParams half = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        half.rightMargin = Ui.dp(a, 4);
        dirRow.addView(longBtn, half);
        dirRow.addView(shortBtn, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        form.addView(dirRow);

        LinearLayout typeRow = Ui.h(a);
        Button marketBtn = Ui.btn(a, "市价单", 1);
        Button limitBtn = Ui.btn(a, "限价单", 0);
        Button stopBtn = Ui.btn(a, "突破单", 0);
        ViewGroup.LayoutParams tlp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        marketBtn.setLayoutParams(tlp);
        limitBtn.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        stopBtn.setLayoutParams(new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        Runnable styleTypes = () -> {
            for (Button b : new Button[]{marketBtn, limitBtn, stopBtn}) {
                boolean on = b.getText().toString().equals(orderType[0]);
                b.setBackground(Ui.bg(on ? Ui.BLUE : Ui.CARD2, 7, on ? 0 : Ui.LINE));
                b.setTextColor(on ? 0xFFFFFFFF : Ui.TEXT);
            }
        };
        marketBtn.setOnClickListener(v -> { orderType[0] = "市价单"; styleTypes.run(); });
        limitBtn.setOnClickListener(v -> { orderType[0] = "限价单"; styleTypes.run(); });
        stopBtn.setOnClickListener(v -> { orderType[0] = "突破单"; styleTypes.run(); });
        LinearLayout.LayoutParams trow = Ui.matchParams(a, 6);
        trow.topMargin = Ui.dp(a, 6);
        form.addView(typeRow, trow);
        styleTypes.run();

        EditText qty = Ui.numberInput(a, "数量", "0.001");
        EditText price = Ui.numberInput(a, "价格（限价/突破单填写）", "");
        EditText lev = Ui.numberInput(a, "杠杆（可选，默认沿用配置）", "");
        form.addView(Ui.label(a, "数量"));
        form.addView(qty);
        form.addView(Ui.label(a, "价格（限价/突破单必填）"));
        form.addView(price);
        form.addView(Ui.label(a, "杠杆（可选，留空沿用配置）"));
        form.addView(lev);
        Button submit = Ui.btn(a, "提交手动开仓（需确认）", 1);
        submit.setOnClickListener(v -> {
            String sym = String.valueOf(symSpin.getSelectedItem());
            String q = qty.getText().toString().trim();
            String p = price.getText().toString().trim();
            if (q.isEmpty()) { a.toast("请填写数量"); return; }
            if (!"市价单".equals(orderType[0]) && p.isEmpty()) { a.toast("请填写价格"); return; }
            JSONObject body = new JSONObject();
            try {
                body.put("symbol", sym);
                body.put("direction", direction[0]);
                body.put("order_type", orderType[0]);
                body.put("quantity", Double.parseDouble(q));
                if (!p.isEmpty()) body.put("price", Double.parseDouble(p));
                if (!lev.getText().toString().trim().isEmpty()) body.put("leverage", Integer.parseInt(lev.getText().toString().trim()));
            } catch (Exception e) {
                a.toast("数量/价格格式不正确");
                return;
            }
            String desc = sym + " · " + direction[0] + " · " + orderType[0] + " · 数量 " + q + (!p.isEmpty() ? " · 价格 " + p : "");
            a.confirm("确认手动下单", desc + "\n\n确定发送委托吗？", () -> postAction(a, "/api/order/manual", body, "委托已提交", () -> a.refreshTab(false)));
        });
        form.addView(submit);
        c.addView(form);

        LinearLayout tradesCard = Ui.card(a);
        JSONArray trades = data.optJSONArray("trades");
        int count = 0;
        if (trades != null) {
            for (int i = 0; i < trades.length(); i++) {
                JSONObject t = trades.optJSONObject(i);
                if (t == null) continue;
                String status = t.optString("status", "");
                if (!"open".equals(status) && !"entry_pending".equals(status) && !"entry_submitting".equals(status)) continue;
                count++;
                String sym = t.optString("symbol", "");
                String tid = t.optString("trade_id", "");
                LinearLayout row = Ui.v(a);
                row.setPadding(0, Ui.dp(a, 5), 0, Ui.dp(a, 5));
                LinearLayout top = Ui.h(a);
                top.addView(Ui.text(a, sym + " " + t.optString("direction", "") + " · " + status, 12, Ui.TEXT, true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                Button edit = Ui.btn(a, "改止损/止盈", 0);
                edit.setOnClickListener(v -> showModifyDialog(a, t));
                top.addView(edit);
                row.addView(top);
                row.addView(Ui.text(a, "入场 " + t.optDouble("entry_price", 0) + " · 止损 " + t.optDouble("stop_loss", 0) + " · TP1 " + t.optDouble("take_profit_1", 0) + " · TP2 " + t.optDouble("take_profit_2", 0), 10, Ui.MUTED, false));
                tradesCard.addView(row);
            }
        }
        tradesCard.addView(Ui.section(a, "跟踪交易 · " + count));
        // put header at top
        LinearLayout tradeWrap = Ui.card(a);
        tradeWrap.addView(Ui.section(a, "跟踪交易 · " + count));
        if (count == 0) tradeWrap.addView(Ui.text(a, "暂无跟踪中的交易", 12, Ui.MUTED, false));
        // move rows from tradesCard excluding first? simpler rebuild directly; skip tradesCard
        if (trades != null) {
            for (int i = 0; i < trades.length(); i++) {
                JSONObject t = trades.optJSONObject(i);
                if (t == null) continue;
                String status = t.optString("status", "");
                if (!"open".equals(status) && !"entry_pending".equals(status) && !"entry_submitting".equals(status)) continue;
                String sym = t.optString("symbol", "");
                LinearLayout top = Ui.h(a);
                top.addView(Ui.text(a, sym + " " + t.optString("direction", "") + " · " + status, 12, Ui.TEXT, true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
                Button edit = Ui.btn(a, "改止损/止盈", 0);
                edit.setOnClickListener(v -> showModifyDialog(a, t));
                top.addView(edit);
                tradeWrap.addView(top);
                tradeWrap.addView(Ui.text(a, "入场 " + t.optDouble("entry_price", 0) + " · 止损 " + t.optDouble("stop_loss", 0) + " · TP1 " + t.optDouble("take_profit_1", 0) + " · TP2 " + t.optDouble("take_profit_2", 0), 10, Ui.MUTED, false));
            }
        }
        c.addView(tradeWrap);
    }

    private static void showModifyDialog(MainActivity a, JSONObject t) {
        LinearLayout box = Ui.v(a);
        int p = Ui.dp(a, 12);
        box.setPadding(p, p, p, p);
        EditText sl = Ui.numberInput(a, "止损", String.valueOf(t.optDouble("stop_loss", 0)));
        EditText tp1 = Ui.numberInput(a, "TP1", String.valueOf(t.optDouble("take_profit_1", 0)));
        EditText tp2 = Ui.numberInput(a, "TP2", String.valueOf(t.optDouble("take_profit_2", 0)));
        box.addView(sl);
        box.addView(tp1);
        box.addView(tp2);
        new AlertDialog.Builder(a).setTitle("修改保护单 · " + t.optString("symbol", ""))
                .setView(box)
                .setNegativeButton("取消", null)
                .setPositiveButton("确认修改", (d, w) -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("trade_id", t.optString("trade_id", ""));
                        body.put("stop_loss", Double.parseDouble(sl.getText().toString().trim()));
                        body.put("tp1", Double.parseDouble(tp1.getText().toString().trim()));
                        body.put("tp2", Double.parseDouble(tp2.getText().toString().trim()));
                    } catch (Exception e) {
                        a.toast("价格格式不正确");
                        return;
                    }
                    postAction(a, "/api/trade/modify", body, "保护单已更新", () -> a.refreshTab(false));
                }).show();
    }

    public static void showStrategy(MainActivity a, LinearLayout c, JSONObject data) {
        JSONObject se = data.optJSONObject("se");
        LinearLayout card = Ui.card(a);
        card.addView(Ui.section(a, "Self-Evolving 多市场"));
        if (se == null || !se.optBoolean("ok", true)) {
            card.addView(Ui.text(a, "Self-Evolving 未连接：" + (se == null ? "无数据" : se.optString("error", "")), 12, Ui.YELLOW, false));
        } else {
            JSONArray markets = se.optJSONArray("markets");
            int n = markets == null ? 0 : markets.length();
            if (n == 0) card.addView(Ui.text(a, "暂无监控市场", 12, Ui.MUTED, false));
            for (int i = 0; i < n; i++) {
                JSONObject m = markets.optJSONObject(i);
                if (m == null) continue;
                String mid = m.optString("id", "");
                boolean paused = m.optBoolean("paused", false);
                boolean tradeEnabled = m.optBoolean("trade_enabled", true);
                LinearLayout row = Ui.h(a);
                row.setPadding(0, Ui.dp(a, 6), 0, Ui.dp(a, 6));
                LinearLayout left = Ui.v(a);
                left.addView(Ui.text(a, m.optString("symbol", "") + (m.optBoolean("active", false) ? " · 当前" : ""), 12, Ui.TEXT, true));
                left.addView(Ui.text(a, m.optString("source", "") + " · " + m.optString("interval", "") + (m.optBoolean("busy", false) ? " · AI 分析中" : ""), 10, Ui.MUTED, false));
                row.addView(left, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

                LinearLayout actions = Ui.v(a);
                int btnWidth = Ui.dp(a, 118);
                Button analysisBtn = Ui.btn(a, paused ? "已停止分析" : "已开启分析", 0);
                analysisBtn.setTextSize(10);
                analysisBtn.setTextColor(paused ? Ui.YELLOW : Ui.GREEN);
                analysisBtn.setGravity(Gravity.CENTER);
                analysisBtn.setPadding(Ui.dp(a, 4), Ui.dp(a, 4), Ui.dp(a, 4), Ui.dp(a, 4));
                LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(btnWidth, ViewGroup.LayoutParams.WRAP_CONTENT);
                alp.bottomMargin = Ui.dp(a, 4);
                analysisBtn.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("market_id", mid);
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/se/toggle", body, actionCb(a, paused ? "已开启分析" : "已停止分析", () -> a.refreshTab(false)));
                });
                actions.addView(analysisBtn, alp);

                Button tradeBtn = Ui.btn(a, tradeEnabled ? "已信号接入下单" : "已暂停信号接入下单", 0);
                tradeBtn.setTextSize(10);
                tradeBtn.setTextColor(tradeEnabled ? Ui.GREEN : Ui.YELLOW);
                tradeBtn.setGravity(Gravity.CENTER);
                tradeBtn.setPadding(Ui.dp(a, 4), Ui.dp(a, 4), Ui.dp(a, 4), Ui.dp(a, 4));
                LinearLayout.LayoutParams trlp = new LinearLayout.LayoutParams(btnWidth, ViewGroup.LayoutParams.WRAP_CONTENT);
                tradeBtn.setOnClickListener(v -> a.confirm(
                        tradeEnabled ? "暂停信号接入下单？" : "开启信号接入下单？",
                        tradeEnabled
                                ? "切换后 SE 仍会继续分析和模拟，但不再向 PA 发送任何实盘指令（新开仓、改止盈止损、自动平仓都停）。\n已有持仓/挂单会保留在交易所，请到「交易」页自行处理。确定吗？"
                                : "切换后该市场的 SE 信号会按当前 PA 设置向币安发实盘订单。确定吗？",
                        () -> {
                            JSONObject body = new JSONObject();
                            try {
                                body.put("market_id", mid);
                                body.put("trade_enabled", !tradeEnabled);
                            } catch (Exception ignored) {
                            }
                            postAction(a, "/api/se/trade", body, tradeEnabled ? "已暂停信号接入下单" : "已开启信号接入下单", () -> a.refreshTab(false));
                        }));
                actions.addView(tradeBtn, trlp);
                row.addView(actions);
                card.addView(row);
            }
        }
        TextView seNote = Ui.text(a, "说明：按钮显示当前状态，点击即可切换。「分析」控制 SE 是否跑 AI（停止后不耗 token）；「下单」控制信号是否发给 PA 实盘（暂停信号接入下单后仍分析/模拟，但不发实盘订单）。有持仓/挂单时也可切换；暂停后不再向 PA 发任何实盘指令，已有持仓/挂单需在「交易」页自行处理。", 10, Ui.MUTED, false);
        seNote.setPadding(0, Ui.dp(a, 6), 0, 0);
        card.addView(seNote);
        c.addView(card);

        LinearLayout danger = Ui.card(a);
        danger.setBackground(Ui.bg(0xFF1d1113, 12, 0xFF5a2428));
        danger.addView(Ui.text(a, "危险操作 · 紧急风控", 12, Ui.RED, true));
        Button flat = Ui.btn(a, "紧急全平（需确认）", 2);
        flat.setOnClickListener(v -> a.confirm("确认紧急全平？", "将撤销白名单品种全部挂单，并以市价平掉所有持仓。\n\n确定继续吗？", () -> {
            JSONObject body = new JSONObject();
            postAction(a, "/api/emergency_close", body, "已执行", () -> a.refreshTab(false));
        }));
        LinearLayout.LayoutParams lp = Ui.matchParams(a, 6);
        lp.topMargin = Ui.dp(a, 8);
        danger.addView(flat, lp);
        Button stop = Ui.btn(a, "停止 Self-Evolving 服务", 0);
        stop.setOnClickListener(v -> a.confirm("停止 Self-Evolving", "将停止本机 127.0.0.1:8777 上的 Self-Evolving 服务，当前模拟局进度会中断。确定吗？", () -> {
            JSONObject body = new JSONObject();
            postAction(a, "/api/se/stop", body, "已停止", () -> a.refreshTab(false));
        }));
        danger.addView(stop);
        c.addView(danger);
    }

    public static void showSettings(MainActivity a, LinearLayout c) {
        LinearLayout conn = Ui.card(a);
        conn.addView(Ui.section(a, "连接"));
        conn.addView(Ui.text(a, apiBase(a), 12, Ui.BLUE_TEXT, false));
        conn.addView(Ui.text(a, "Token：" + (a.api.hasConnection() ? "已保存（本机）" : "未配置"), 11, Ui.MUTED, false));
        c.addView(conn);
        String[][] items = {
                {"exchange", "交易所设置", "交易通道 / 行情数据源 / 凭证 / 风控 / 白名单"},
                {"model", "AI 模型配置", "Base URL / 模型 / Key / Thinking / Reasoning"},
                {"general", "通用与通知", "分析参数 / 交易倾向 / 飞书通知"},
                {"display", "显示 / 决策树 / 演示", "字号 / 播放时长 / 缩放 / 演示模式"},
                {"analysis", "获取数据 / 提交分析", "行情拉取 → 两阶段 AI 分析"},
                {"connection", "连接配置", "服务器地址与 Token"},
        };
        for (String[] item : items) {
            LinearLayout card = Ui.card(a);
            LinearLayout row = Ui.h(a);
            LinearLayout left = Ui.v(a);
            left.addView(Ui.text(a, item[1], 13, Ui.TEXT, true));
            left.addView(Ui.text(a, item[2], 10, Ui.MUTED, false));
            row.addView(left, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
            row.addView(Ui.text(a, "›", 18, Ui.DIM, false));
            card.addView(row);
            card.setOnClickListener(v -> a.openSubpage(item[0]));
            c.addView(card);
        }
    }

    private static String apiBase(MainActivity a) {
        return a.api.getBase();
    }

    public static void showExchange(MainActivity a, LinearLayout c) { ConfigPages.showExchange(a, c); }
    public static void showAiModel(MainActivity a, LinearLayout c) { ConfigPages.showAiModel(a, c); }
    public static void showPnl(MainActivity a, LinearLayout c) { ConfigPages.showPnl(a, c); }
    public static void showGeneral(MainActivity a, LinearLayout c) { ToolPages.showGeneral(a, c); }
    public static void showDisplay(MainActivity a, LinearLayout c) { ToolPages.showDisplay(a, c); }
    public static void showAnalysis(MainActivity a, LinearLayout c) { ToolPages.showAnalysis(a, c); }

    public static void showConnection(MainActivity a, LinearLayout c) {
        EditText base = Ui.input(a, ApiClient.DEFAULT_BASE, a.api.getBase());
        base.setTextSize(13);
        EditText token = Ui.input(a, "访问 Token", a.api.getToken());
        token.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        EditText seBase = Ui.input(a, "留空自动（/pa → /se/）", a.api.getSeBaseOverride());
        seBase.setTextSize(13);
        LinearLayout card = Ui.card(a);
        card.addView(Ui.section(a, "服务器连接"));
        card.addView(Ui.label(a, "服务器地址"));
        card.addView(base);
        card.addView(Ui.label(a, "Token"));
        card.addView(token);
        card.addView(Ui.label(a, "SE 页面地址（可选）"));
        card.addView(seBase);
        Button save = Ui.btn(a, "保存并测试连接", 1);
        save.setOnClickListener(v -> {
            a.api.saveConnection(base.getText().toString().trim(), token.getText().toString().trim());
            a.api.saveSeBase(seBase.getText().toString().trim());
            a.apiGet("/api/control/state", new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    a.toast("连接成功");
                    a.backPressed();
                }
                @Override public void onError(String error) {
                    a.toast("连接失败：" + error);
                }
            });
        });
        card.addView(save);
        c.addView(card);
        c.addView(Ui.text(a, "Token 保存在本机 SharedPreferences；当前链路为 HTTP 公网传输，请勿泄露地址中的 Token。", 10, Ui.MUTED, false));
    }
}
