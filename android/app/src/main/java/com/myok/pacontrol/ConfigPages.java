package com.myok.pacontrol;

import android.app.AlertDialog;
import android.text.InputType;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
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

public class ConfigPages {
    static void loading(MainActivity a, LinearLayout c, String text) {
        c.removeAllViews();
        c.addView(Ui.text(a, text, 13, Ui.MUTED, false));
    }

    static void showError(MainActivity a, LinearLayout c, String err) {
        c.removeAllViews();
        c.addView(Ui.text(a, "加载失败：" + err, 13, Ui.RED, false));
    }

    static void setSpinner(Spinner sp, List<String> items) {
        ArrayAdapter<String> ad = new ArrayAdapter<>(sp.getContext(), android.R.layout.simple_spinner_item, new ArrayList<>(items));
        ad.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        sp.setAdapter(ad);
    }

    static double num(EditText e, double def) {
        try {
            return Double.parseDouble(e.getText().toString().trim());
        } catch (Exception ex) {
            return def;
        }
    }

    static int integer(EditText e, int def) {
        try {
            return Integer.parseInt(e.getText().toString().trim());
        } catch (Exception ex) {
            return def;
        }
    }

    static String str(EditText e) {
        return e.getText().toString().trim();
    }

    // ── Exchange settings ───────────────────────────────────────────────────
    public static void showExchange(MainActivity a, LinearLayout c) {
        loading(a, c, "正在读取交易所设置…");
        a.apiGet("/api/settings", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                JSONObject t = data.optJSONObject("trading");
                if (t == null) t = new JSONObject();
                c.removeAllViews();
                LinearLayout form = Ui.card(a);
                form.addView(Ui.section(a, "交易通道 · 币安合约 USDⓈ-M 永续"));
                Switch enabled = Ui.switchView(a, "启用自动交易", t.optBoolean("enabled", false));
                form.addView(enabled);
                TextView enabledNote = Ui.text(a, "关闭仅停止实盘下单，不会停止 SE 的 AI 分析；要停止 SE 分析并省 token，请到「策略」页逐个市场点「暂停」。", 10, Ui.MUTED, false);
                enabledNote.setPadding(0, 0, 0, Ui.dp(a, 4));
                form.addView(enabledNote);
                form.addView(Ui.label(a, "交易环境"));
                Spinner env = Ui.spinner(a, Arrays.asList("模拟盘", "测试网", "实盘"));
                if (t.optBoolean("paper_mode", false)) env.setSelection(0);
                else if (t.optBoolean("testnet", false)) env.setSelection(1);
                else env.setSelection(2);
                form.addView(env);
                form.addView(Ui.label(a, "确认模式"));
                Spinner confirm = Ui.spinner(a, Arrays.asList("auto", "confirm"));
                if ("confirm".equals(t.optString("confirm_mode", "auto"))) confirm.setSelection(1);
                form.addView(confirm);
                EditText key = Ui.input(a, t.optBoolean("api_key_configured", false) ? "API Key（已配置，留空不改）" : "API Key（未配置）", "");
                EditText secret = Ui.input(a, t.optBoolean("api_key_configured", false) ? "API Secret（已配置，留空不改）" : "API Secret（未配置）", "");
                secret.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                form.addView(Ui.label(a, "实盘 API Key"));
                form.addView(key);
                form.addView(Ui.label(a, "实盘 API Secret"));
                form.addView(secret);
                EditText tkey = Ui.input(a, t.optBoolean("testnet_key_configured", false) ? "已配置，留空不改" : "测试网 API Key（可选）", "");
                EditText tsecret = Ui.input(a, t.optBoolean("testnet_key_configured", false) ? "已配置，留空不改" : "测试网 API Secret（可选）", "");
                tsecret.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                form.addView(Ui.label(a, "测试网 API Key"));
                form.addView(tkey);
                form.addView(Ui.label(a, "测试网 API Secret"));
                form.addView(tsecret);
                c.addView(form);

                LinearLayout risk = Ui.card(a);
                risk.addView(Ui.section(a, "资金 / 风控 / 白名单"));
                EditText principal = Ui.numberInput(a, "投入本金", String.valueOf(t.optDouble("principal_usdt", 0)));
                EditText paperBal = Ui.numberInput(a, "模拟初始资金", String.valueOf(t.optDouble("paper_initial_balance", 10000)));
                EditText riskPct = Ui.numberInput(a, "单笔风险 %", String.valueOf(t.optDouble("risk_per_trade_pct", 1)));
                EditText lev = Ui.numberInput(a, "杠杆", String.valueOf(t.optInt("leverage", 5)));
                EditText maxPos = Ui.numberInput(a, "最大持仓", String.valueOf(t.optInt("max_positions", 5)));
                EditText dailyLoss = Ui.numberInput(a, "日亏熔断 %", String.valueOf(t.optDouble("daily_loss_limit_pct", 2)));
                EditText minConf = Ui.numberInput(a, "最低置信度", String.valueOf(t.optInt("min_confidence", 60)));
                EditText maxDev = Ui.numberInput(a, "挂单最大偏离 %", String.valueOf(t.optDouble("max_price_deviation_pct", 3)));
                risk.addView(Ui.label(a, "投入本金（USDT，仅看板展示）"));
                risk.addView(principal);
                risk.addView(Ui.label(a, "模拟盘初始资金（USDT）"));
                risk.addView(paperBal);
                risk.addView(Ui.label(a, "单笔风险比例（占可用权益 %）"));
                risk.addView(riskPct);
                risk.addView(Ui.label(a, "杠杆（x）"));
                risk.addView(lev);
                risk.addView(Ui.label(a, "最大同时持仓数"));
                risk.addView(maxPos);
                risk.addView(Ui.label(a, "日亏损熔断（占权益 %）"));
                risk.addView(dailyLoss);
                risk.addView(Ui.label(a, "最低交易置信度（0-100）"));
                risk.addView(minConf);
                risk.addView(Ui.label(a, "挂单价最大偏离现价（%）"));
                risk.addView(maxDev);
                risk.addView(Ui.label(a, "品种白名单（逗号分隔）"));
                EditText symbols = Ui.input(a, "BTCUSDT,ETHUSDT", t.optString("symbols", ""));
                risk.addView(symbols);
                Button save = Ui.btn(a, "保存交易设置", 1);
                save.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("enabled", enabled.isChecked());
                        int ep = env.getSelectedItemPosition();
                        body.put("paper_mode", ep == 0);
                        body.put("testnet", ep == 1);
                        body.put("confirm_mode", confirm.getSelectedItemPosition() == 0 ? "auto" : "confirm");
                        body.put("principal_usdt", num(principal, 0));
                        body.put("paper_initial_balance", num(paperBal, 10000));
                        body.put("risk_per_trade_pct", num(riskPct, 1));
                        body.put("leverage", integer(lev, 5));
                        body.put("max_positions", integer(maxPos, 5));
                        body.put("daily_loss_limit_pct", num(dailyLoss, 2));
                        body.put("min_confidence", integer(minConf, 60));
                        body.put("max_price_deviation_pct", num(maxDev, 3));
                        body.put("symbols", str(symbols));
                        if (!str(key).isEmpty() && !str(secret).isEmpty()) {
                            body.put("api_key", str(key));
                            body.put("api_secret", str(secret));
                        }
                        if (!str(tkey).isEmpty() && !str(tsecret).isEmpty()) {
                            body.put("testnet_api_key", str(tkey));
                            body.put("testnet_api_secret", str(tsecret));
                        }
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/trading", body, Pages.actionCb(a, "交易设置已保存", null));
                });
                risk.addView(save);
                c.addView(risk);

                JSONObject gen = data.optJSONObject("general");
                if (gen == null) gen = new JSONObject();
                JSONArray srcArr = data.optJSONArray("market_sources");
                final List<String> srcKinds = new ArrayList<>();
                final List<String> srcLabels = new ArrayList<>();
                if (srcArr != null) for (int i = 0; i < srcArr.length(); i++) {
                    JSONObject s = srcArr.optJSONObject(i);
                    if (s == null) continue;
                    srcKinds.add(s.optString("kind", "binance_futures"));
                    srcLabels.add(s.optString("label", s.optString("kind", "")));
                }
                if (srcKinds.isEmpty()) {
                    srcKinds.add("binance_futures");
                    srcLabels.add("币安合约（直连）");
                }
                LinearLayout mkt = Ui.card(a);
                mkt.addView(Ui.section(a, "行情数据源 / 默认品种"));
                mkt.addView(Ui.label(a, "行情数据源"));
                Spinner srcSpin = Ui.spinner(a, srcLabels);
                String curSrc = gen.optString("last_data_source", "binance_futures");
                for (int i = 0; i < srcKinds.size(); i++) if (srcKinds.get(i).equals(curSrc)) srcSpin.setSelection(i);
                mkt.addView(srcSpin);
                EditText defSym = Ui.input(a, "如 BTCUSDT / XAUUSD", gen.optString("last_symbol", "BTCUSDT"));
                mkt.addView(Ui.label(a, "默认品种"));
                mkt.addView(defSym);
                final List<String> tfs = Arrays.asList("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d");
                Spinner defTf = Ui.spinner(a, tfs);
                String curTf = gen.optString("last_timeframe", "15m");
                for (int i = 0; i < tfs.size(); i++) if (tfs.get(i).equals(curTf)) defTf.setSelection(i);
                mkt.addView(Ui.label(a, "默认周期"));
                mkt.addView(defTf);
                Button saveMkt = Ui.btn(a, "保存行情默认设置", 0);
                saveMkt.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        int idx = srcSpin.getSelectedItemPosition();
                        body.put("last_data_source", srcKinds.get(Math.max(0, idx)));
                        body.put("last_symbol", ConfigPages.str(defSym));
                        body.put("last_timeframe", String.valueOf(defTf.getSelectedItem()));
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/general", body, Pages.actionCb(a, "行情默认设置已保存", null));
                });
                mkt.addView(saveMkt);
                c.addView(mkt);

                LinearLayout tools = Ui.card(a);
                tools.addView(Ui.section(a, "预检 / 环境切换"));
                final TextView out = Ui.text(a, "", 11, Ui.MUTED, false);
                out.setPadding(0, Ui.dp(a, 6), 0, Ui.dp(a, 6));
                LinearLayout r1 = Ui.h(a);
                Button preLive = Ui.btn(a, "实盘预检", 0);
                Button preTest = Ui.btn(a, "测试网预检", 0);
                preLive.setOnClickListener(v -> runPreflight(a, out, "live"));
                preTest.setOnClickListener(v -> runPreflight(a, out, "testnet"));
                r1.addView(preLive, Ui.weightParams(1f, 0));
                r1.addView(preTest, Ui.weightParams(1f, 0));
                tools.addView(r1);
                LinearLayout r2 = Ui.h(a);
                Button toPaper = Ui.btn(a, "切换为模拟盘", 0);
                Button toLive = Ui.btn(a, "切换为实盘", 2);
                toPaper.setOnClickListener(v -> a.confirm("确认切换为模拟盘", "将归档旧模式状态并应用模拟盘默认风控参数，同时自动重置 Self-Evolving 并同步白名单币种/周期；不会平掉交易所实际持仓。确定吗？", () -> switchEnv(a, out, "paper")));
                toLive.setOnClickListener(v -> a.confirm("确认切换为实盘", "将归档旧状态并应用实盘默认参数，同时自动重置 Self-Evolving 并同步白名单币种/周期（不平仓），完成后需填写实盘 Key 与预检。确定吗？", () -> switchEnv(a, out, "live")));
                LinearLayout.LayoutParams r2lp = Ui.matchParams(a, 6);
                r2lp.topMargin = Ui.dp(a, 4);
                r2.addView(toPaper, Ui.weightParams(1f, 0));
                r2.addView(toLive, Ui.weightParams(1f, 0));
                tools.addView(r2, r2lp);
                LinearLayout r3 = Ui.h(a);
                Button resetPaper = Ui.btn(a, "重置模拟盘", 0);
                resetPaper.setOnClickListener(v -> a.confirm("确认重置模拟盘", "将清空模拟盘持仓/挂单/记录并重置为初始资金，确定吗？", () -> {
                    JSONObject b = new JSONObject();
                    Pages.postAction(a, "/api/paper/reset", b, "模拟盘已重置", null);
                }));
                Button emergency = Ui.btn(a, "紧急平仓", 2);
                emergency.setOnClickListener(v -> a.confirm("确认紧急平仓", "将撤销白名单品种全部挂单并市价平掉所有持仓，确定吗？", () -> {
                    JSONObject b = new JSONObject();
                    Pages.postAction(a, "/api/emergency_close", b, "已执行", null);
                }));
                LinearLayout.LayoutParams r3lp = Ui.matchParams(a, 6);
                r3lp.topMargin = Ui.dp(a, 4);
                r3.addView(resetPaper, Ui.weightParams(1f, 0));
                r3.addView(emergency, Ui.weightParams(1f, 0));
                tools.addView(r3, r3lp);
                Button stop = Ui.btn(a, "停止 Self-Evolving 服务", 0);
                stop.setOnClickListener(v -> a.confirm("停止 Self-Evolving", "将停止 127.0.0.1:8777 服务，确定吗？", () -> {
                    JSONObject b = new JSONObject();
                    Pages.postAction(a, "/api/se/stop", b, "已停止", null);
                }));
                tools.addView(stop);
                tools.addView(out);
                c.addView(tools);
            }
            @Override public void onError(String error) {
                showError(a, c, error);
            }
        });
    }

    private static void runPreflight(MainActivity a, TextView out, String env) {
        out.setTextColor(Ui.MUTED);
        out.setText("正在运行预检…");
        JSONObject body = new JSONObject();
        try {
            body.put("env", env);
        } catch (Exception ignored) {
        }
        a.apiPost("/api/env/preflight", body, new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                boolean ok = data.optBoolean("ok", false);
                out.setTextColor(ok ? Ui.GREEN : Ui.RED);
                out.setText(data.optString("output", data.optString("message", "")));
            }
            @Override public void onError(String error) {
                out.setTextColor(Ui.RED);
                out.setText("预检失败：" + error);
            }
        });
    }

    private static void switchEnv(MainActivity a, TextView out, String target) {
        JSONObject body = new JSONObject();
        try {
            body.put("target", target);
            body.put("confirm", true);
        } catch (Exception ignored) {
        }
        out.setTextColor(Ui.MUTED);
        out.setText("正在切换环境并重置 Self-Evolving…");
        a.apiPost("/api/env/switch", body, new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                boolean ok = data.optBoolean("ok", false);
                out.setTextColor(ok ? Ui.GREEN : Ui.RED);
                out.setText(data.optString("output", data.optString("message", "")));
            }
            @Override public void onError(String error) {
                out.setTextColor(Ui.RED);
                out.setText("切换失败：" + error);
            }
        });
    }

    // ── AI model ────────────────────────────────────────────────────────────
    public static void showAiModel(MainActivity a, LinearLayout c) {
        loading(a, c, "正在读取模型配置…");
        a.apiGet("/api/settings", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                JSONObject p = data.optJSONObject("provider");
                if (p == null) p = new JSONObject();
                c.removeAllViews();
                LinearLayout card = Ui.card(a);
                card.addView(Ui.section(a, "AI 模型配置 · PA / Self-Evolving 共用"));
                card.addView(Ui.label(a, "Base URL"));
                EditText base = Ui.input(a, "https://.../v1", p.optString("base_url", ""));
                EditText model = Ui.input(a, "模型 model", p.optString("model", ""));
                EditText key = Ui.input(a, p.optBoolean("has_key", false) ? "API Key（" + p.optString("key_mask", "") + "，留空不改）" : "API Key", "");
                key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                EditText glm = Ui.input(a, p.optBoolean("has_backup_glm_key", false) ? "GLM 备用 Key（" + p.optString("backup_glm_key_mask", "") + "，留空不改）" : "GLM 备用 Key（可选）", "");
                glm.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                card.addView(Ui.label(a, "Base URL"));
                card.addView(base);
                card.addView(Ui.label(a, "模型 model"));
                card.addView(model);
                card.addView(Ui.label(a, "API Key"));
                card.addView(key);
                card.addView(Ui.label(a, "GLM 备用 Key（可选）"));
                card.addView(glm);
                Switch thinking = Ui.switchView(a, "启用 Thinking", p.optBoolean("thinking", true));
                card.addView(thinking);
                card.addView(Ui.label(a, "Reasoning Effort"));
                Spinner effort = Ui.spinner(a, Arrays.asList("low", "medium", "high", "max"));
                String curEffort = p.optString("reasoning_effort", "low");
                for (int i = 0; i < 4; i++) if (effort.getItemAtPosition(i).equals(curEffort)) effort.setSelection(i);
                card.addView(effort);
                EditText ctx = Ui.numberInput(a, "上下文窗口 tokens", String.valueOf(p.optInt("context_window", 128000)));
                card.addView(Ui.label(a, "上下文窗口（tokens）"));
                card.addView(ctx);
                Button save = Ui.btn(a, "保存模型配置", 1);
                save.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("base_url", str(base));
                        body.put("model", str(model));
                        if (!str(key).isEmpty()) body.put("api_key", str(key));
                        if (!str(glm).isEmpty()) body.put("backup_glm_api_key", str(glm));
                        body.put("thinking", thinking.isChecked());
                        body.put("reasoning_effort", String.valueOf(effort.getSelectedItem()));
                        body.put("context_window", integer(ctx, 128000));
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/provider", body, Pages.actionCb(a, "模型配置已保存", null));
                });
                card.addView(save);
                c.addView(card);
                c.addView(Ui.text(a, "保存后写入 PA Agent config/settings.json 的 provider；Self-Evolving 下次调用自动生效。", 10, Ui.MUTED, false));
            }
            @Override public void onError(String error) {
                showError(a, c, error);
            }
        });
    }

    // ── PnL stats ───────────────────────────────────────────────────────────
    public static void showPnl(MainActivity a, LinearLayout c) {
        loading(a, c, "正在读取盈亏统计…");
        a.apiGet("/api/pnl", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject rep) {
                c.removeAllViews();
                if (!rep.optBoolean("available", false) && rep.optJSONObject("totals") == null) {
                    c.addView(Ui.text(a, "暂无盈亏数据", 13, Ui.MUTED, false));
                    return;
                }
                JSONObject totals = rep.optJSONObject("totals");
                if (totals == null) totals = new JSONObject();
                JSONObject cost = rep.optJSONObject("cost");
                if (cost == null) cost = new JSONObject();
                double netProfit = Pages.dbl(rep, "net_profit_usdt", Pages.dbl(totals, "trade_pnl", 0));
                double tradePnl = Pages.dbl(totals, "trade_pnl", 0);
                double realized = Pages.dbl(totals, "realized", 0);
                double unrealized = Pages.dbl(totals, "unrealized", 0);
                double maxDd = Pages.dbl(totals, "max_drawdown", 0);
                boolean hasEqb = rep.has("equity_baseline") && !rep.isNull("equity_baseline");
                double eqb = hasEqb ? Pages.dbl(rep, "equity_baseline", 0) : 0;
                boolean hasPeriod = rep.has("period_pnl_usdt") && !rep.isNull("period_pnl_usdt");
                double periodPnl = hasPeriod ? Pages.dbl(rep, "period_pnl_usdt", 0) : 0;
                double periodCostCny = Pages.dbl(cost, "total_cost_cny", 0);
                double periodCostUsdt = Pages.dbl(cost, "total_cost_usdt", 0);
                double allCostCny = cost.has("all_total_cost_cny") ? Pages.dbl(cost, "all_total_cost_cny", 0) : periodCostCny;
                double allCostUsdt = cost.has("all_total_cost_usdt") ? Pages.dbl(cost, "all_total_cost_usdt", 0) : periodCostUsdt;
                boolean hasPeriodNet = rep.has("period_net_profit_usdt") && !rep.isNull("period_net_profit_usdt");
                double periodNet = hasPeriodNet ? Pages.dbl(rep, "period_net_profit_usdt", 0)
                        : (hasPeriod ? periodPnl - periodCostUsdt : netProfit);
                JSONObject seInfo = rep.optJSONObject("self_evolving");
                final String seSummary = seInfo != null ? seInfo.optString("summary", "") : "";
                String resetMsgBase = "输入期初权益 / 投入本金（USDT），会把该值作为期初权益并同步投入本金，本期盈亏从 0 开始重新统计。实盘不删除币安历史；模拟盘会重置模拟账户；AI 成本从当前值重新累计。";
                final String resetMsg = seSummary.isEmpty() ? resetMsgBase
                        : resetMsgBase + "\n\n当前 SE 市场：" + seSummary
                        + "\n勾选重置后可在下方逐币种选择同步周期（已有则保留，缺失则添加）。";
                LinearLayout main = Ui.card(a);
                JSONObject baseline = rep.optJSONObject("baseline");
                String baseNote = baseline != null && !baseline.optString("reset_at", "").isEmpty()
                        ? " · 统计起点 " + baseline.optString("reset_at", "") : "";
                main.addView(Ui.section(a, "汇总 · " + rep.optString("generated_at", "") + baseNote));
                String[][] cells = {
                        {"扣成本净利", Pages.fmtSigned(netProfit)},
                        {"总权益", Pages.money(Pages.dbl(totals, "equity", 0)) + " U"},
                        {"本期盈亏", hasPeriod ? Pages.fmtSigned(periodPnl) + " U" : "—"},
                        {"期初权益", eqb > 0 ? Pages.money(eqb) + " U" : "—"},
                        {"交易盈亏", Pages.fmtSigned(tradePnl)},
                        {"已实现", Pages.fmtSigned(realized)},
                        {"浮动盈亏", Pages.fmtSigned(unrealized)},
                        {"最大回撤", Pages.fmtSigned(maxDd)},
                        {"平仓事件", String.valueOf(totals.optInt("events", 0)) + " 笔"},
                        {"胜率", totals.has("win_rate") ? String.format(Locale.US, "%.1f%%", Pages.dbl(totals, "win_rate", 0)) : "—"},
                        {"均盈", Pages.fmtSigned(Pages.dbl(totals, "avg_win", 0))},
                        {"均亏", Pages.fmtSigned(Pages.dbl(totals, "avg_loss", 0))},
                        {"盈亏比", totals.has("profit_factor") ? String.format(Locale.US, "%.2f", Pages.dbl(totals, "profit_factor", 0)) : "—"},
                        {"本期AI成本", "¥" + Pages.money(periodCostCny) + " / " + Pages.money(periodCostUsdt) + " U"},
                        {"AI成本(累计)", "¥" + Pages.money(allCostCny) + " / " + Pages.money(allCostUsdt) + " U"},
                        {"本期净盈亏(扣AI成本)", (hasPeriod || hasPeriodNet) ? Pages.fmtSigned(periodNet) + " U" : "—"},
                };
                Pages.gridFields(a, main, cells, new int[]{
                        Pages.tone(netProfit), 0, hasPeriod ? Pages.tone(periodPnl) : 0, 0,
                        Pages.tone(tradePnl), Pages.tone(realized),
                        Pages.tone(unrealized), Pages.tone(maxDd),
                        0, 0, 0, 0, 0, 0, 0,
                        (hasPeriod || hasPeriodNet) ? Pages.tone(periodNet) : 0,
                });
                c.addView(main);

                // 1) 各币种盈亏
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
                    symChartCard.addView(symChart, new LinearLayout.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 145)));
                }
                c.addView(symChartCard);

                // 2) 累计已实现盈亏曲线
                LinearLayout curveCard = Ui.card(a);
                curveCard.addView(Ui.section(a, "累计已实现盈亏曲线（USDT）"));
                JSONArray curve = rep.optJSONArray("curve");
                List<Float> curveVals = new ArrayList<>();
                if (curve != null) for (int i = 0; i < curve.length(); i++) {
                    JSONObject pt = curve.optJSONObject(i);
                    if (pt != null) curveVals.add((float) pt.optDouble("cum", 0));
                }
                ChartViews.LineChart lineChart = new ChartViews.LineChart(a, curveVals);
                curveCard.addView(lineChart, new LinearLayout.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 150)));
                c.addView(curveCard);

                // 3) 每日已实现盈亏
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
                    dailyCard.addView(dailyChart, new LinearLayout.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 120)));
                }
                c.addView(dailyCard);

                // 4) 每笔平仓事件盈亏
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
                    evChartCard.addView(evChart, new LinearLayout.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, Ui.dp(a, 125)));
                }
                c.addView(evChartCard);

                // 分币种明细
                LinearLayout perCard = Ui.card(a);
                perCard.addView(Ui.section(a, "各币种表现明细"));
                if (per == null || per.length() == 0) perCard.addView(Ui.text(a, "暂无", 12, Ui.MUTED, false));
                if (per != null) for (int i = 0; i < per.length(); i++) {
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
                    perCard.addView(box);
                }
                c.addView(perCard);

                // 每笔事件列表
                LinearLayout evCard = Ui.card(a);
                evCard.addView(Ui.section(a, "每笔平仓事件明细 · " + en));
                if (en == 0) evCard.addView(Ui.text(a, "暂无事件", 12, Ui.MUTED, false));
                for (int i = Math.max(0, en - 30); i < en; i++) {
                    JSONObject e = evs.optJSONObject(i);
                    if (e == null) continue;
                    double pnl = Pages.dbl(e, "pnl", 0);
                    LinearLayout row = Ui.h(a);
                    row.setPadding(0, Ui.dp(a, 3), 0, Ui.dp(a, 3));
                    row.addView(Ui.text(a, e.optString("time_str", ""), 10, Ui.MUTED, false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f));
                    row.addView(Ui.text(a, e.optString("symbol_short", e.optString("symbol", "")), 11, Ui.TEXT, false), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f));
                    row.addView(Ui.text(a, Pages.fmtSigned(pnl), 11, Pages.tone(pnl), true), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f));
                    evCard.addView(row);
                }
                c.addView(evCard);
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
                                                .setPositiveButton("知道了", (dd, ww) -> a.openSubpage("pnl")).show();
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
            @Override public void onError(String error) {
                showError(a, c, error);
            }
        });
    }
}
