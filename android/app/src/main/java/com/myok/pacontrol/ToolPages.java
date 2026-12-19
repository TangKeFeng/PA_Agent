package com.myok.pacontrol;

import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public class ToolPages {
    // ── General + Feishu ────────────────────────────────────────────────────
    public static void showGeneral(MainActivity a, LinearLayout c) {
        ConfigPages.loading(a, c, "正在读取通用配置…");
        a.apiGet("/api/settings", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                JSONObject g = data.optJSONObject("general");
                JSONObject f = data.optJSONObject("feishu");
                if (g == null) g = new JSONObject();
                if (f == null) f = new JSONObject();
                c.removeAllViews();

                LinearLayout card = Ui.card(a);
                card.addView(Ui.section(a, "分析与交易倾向"));
                EditText barCount = Ui.numberInput(a, "分析K线数量", String.valueOf(g.optInt("analysis_bar_count", 100)));
                EditText incBars = Ui.numberInput(a, "增量分析最大新增K线", String.valueOf(g.optInt("incremental_max_new_bars", 10)));
                EditText refresh = Ui.numberInput(a, "刷新间隔 ms", String.valueOf(g.optInt("refresh_interval_ms", 1000)));
                EditText confThreshold = Ui.numberInput(a, "下单置信度门槛", String.valueOf(g.optInt("decision_confidence_threshold", 0)));
                card.addView(Ui.label(a, "分析使用 K 线数量（根）"));
                card.addView(barCount);
                card.addView(Ui.label(a, "增量分析最大新增 K 线（根）"));
                card.addView(incBars);
                card.addView(Ui.label(a, "行情刷新间隔（毫秒）"));
                card.addView(refresh);
                card.addView(Ui.label(a, "下单置信度门槛（0=关闭）"));
                card.addView(confThreshold);
                card.addView(Ui.label(a, "交易倾向"));
                final List<String> stances = Arrays.asList("conservative", "balanced", "aggressive", "extreme_aggressive");
                Spinner stance = Ui.spinner(a, stances);
                for (int i = 0; i < stances.size(); i++) if (stances.get(i).equals(g.optString("decision_stance", "balanced"))) stance.setSelection(i);
                card.addView(stance);
                Switch keep = Ui.switchView(a, "持续跟踪分析（新K线自动分析）", g.optBoolean("keep_analysis", false));
                Switch cancelRetry = Ui.switchView(a, "重试后取消持续跟踪分析", g.optBoolean("cancel_keep_analysis_on_retry", false));
                Switch alert = Ui.switchView(a, "下单机会提醒", g.optBoolean("alert_on_order_opportunity", true));
                Switch nextBar = Ui.switchView(a, "下根K线预期", g.optBoolean("enable_next_bar_prediction", false));
                Switch flowAuto = Ui.switchView(a, "决策树自动播放", g.optBoolean("decision_flow_auto_play", true));
                Switch autoResume = Ui.switchView(a, "分析完成后自动恢复实时更新", g.optBoolean("auto_resume_chart_after_analysis", false));
                card.addView(keep);
                card.addView(cancelRetry);
                card.addView(alert);
                card.addView(nextBar);
                card.addView(flowAuto);
                card.addView(autoResume);
                Button save = Ui.btn(a, "保存通用设置", 1);
                save.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("analysis_bar_count", ConfigPages.integer(barCount, 100));
                        body.put("incremental_max_new_bars", ConfigPages.integer(incBars, 10));
                        body.put("refresh_interval_ms", ConfigPages.integer(refresh, 1000));
                        body.put("decision_confidence_threshold", ConfigPages.integer(confThreshold, 0));
                        body.put("decision_stance", String.valueOf(stance.getSelectedItem()));
                        body.put("keep_analysis", keep.isChecked());
                        body.put("cancel_keep_analysis_on_retry", cancelRetry.isChecked());
                        body.put("alert_on_order_opportunity", alert.isChecked());
                        body.put("enable_next_bar_prediction", nextBar.isChecked());
                        body.put("decision_flow_auto_play", flowAuto.isChecked());
                        body.put("auto_resume_chart_after_analysis", autoResume.isChecked());
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/general", body, Pages.actionCb(a, "通用设置已保存", null));
                });
                card.addView(save);
                c.addView(card);

                LinearLayout fcard = Ui.card(a);
                fcard.addView(Ui.section(a, "飞书通知"));
                Switch fEnabled = Ui.switchView(a, "启用飞书通知", f.optBoolean("enabled", false));
                Switch fOrderOnly = Ui.switchView(a, "仅下单信号通知", f.optBoolean("notify_on_order_only", true));
                EditText webhook = Ui.input(a, f.optBoolean("has_webhook", false) ? "Webhook URL（" + f.optString("webhook_mask", "") + "，留空不改）" : "Webhook URL", "");
                EditText secret = Ui.input(a, f.optBoolean("secret_configured", false) ? "签名密钥 Secret（已配置，留空不改）" : "签名密钥 Secret（可选）", "");
                secret.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                EditText appId = Ui.input(a, "App ID（可选）", f.optString("app_id", ""));
                EditText appSecret = Ui.input(a, f.optBoolean("has_app_secret", false) ? "App Secret（已配置，留空不改）" : "App Secret（可选）", "");
                appSecret.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                fcard.addView(fEnabled);
                fcard.addView(fOrderOnly);
                fcard.addView(Ui.label(a, "Webhook URL"));
                fcard.addView(webhook);
                fcard.addView(Ui.label(a, "签名密钥 Secret（可选）"));
                fcard.addView(secret);
                fcard.addView(Ui.label(a, "App ID（可选）"));
                fcard.addView(appId);
                fcard.addView(Ui.label(a, "App Secret（可选）"));
                fcard.addView(appSecret);
                Button fsave = Ui.btn(a, "保存通知设置", 1);
                fsave.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("enabled", fEnabled.isChecked());
                        body.put("notify_on_order_only", fOrderOnly.isChecked());
                        if (!ConfigPages.str(webhook).isEmpty()) body.put("webhook_url", ConfigPages.str(webhook));
                        if (!ConfigPages.str(secret).isEmpty()) body.put("secret", ConfigPages.str(secret));
                        if (!ConfigPages.str(appId).isEmpty()) body.put("app_id", ConfigPages.str(appId));
                        if (!ConfigPages.str(appSecret).isEmpty()) body.put("app_secret", ConfigPages.str(appSecret));
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/feishu", body, Pages.actionCb(a, "飞书通知已保存", null));
                });
                fcard.addView(fsave);
                c.addView(fcard);

                JSONObject em = data.optJSONObject("email");
                if (em == null) em = new JSONObject();
                LinearLayout ecard = Ui.card(a);
                ecard.addView(Ui.section(a, "邮箱通知（SMTP）"));
                Switch eEnabled = Ui.switchView(a, "启用邮箱通知", em.optBoolean("enabled", false));
                ecard.addView(eEnabled);
                EditText eHost = Ui.input(a, "smtp.qq.com", em.optString("smtp_host", ""));
                ecard.addView(Ui.label(a, "SMTP 主机"));
                ecard.addView(eHost);
                EditText ePort = Ui.numberInput(a, "465", String.valueOf(em.optInt("smtp_port", 465)));
                ecard.addView(Ui.label(a, "SMTP 端口（SSL 常用 465，STARTTLS 常用 587）"));
                ecard.addView(ePort);
                Switch eSsl = Ui.switchView(a, "SSL 加密", em.optBoolean("use_ssl", true));
                Switch eStartTls = Ui.switchView(a, "STARTTLS（非 SSL 时使用）", em.optBoolean("use_starttls", false));
                ecard.addView(eSsl);
                ecard.addView(eStartTls);
                EditText eUser = Ui.input(a, "登录用户名/发件邮箱", em.optString("username", ""));
                ecard.addView(Ui.label(a, "用户名"));
                ecard.addView(eUser);
                EditText ePwd = Ui.input(a, em.optBoolean("password_configured", false) ? "已保存（留空不改）" : "SMTP 密码/授权码", "");
                ePwd.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                ecard.addView(Ui.label(a, "密码/授权码"));
                ecard.addView(ePwd);
                EditText eFrom = Ui.input(a, "留空使用用户名", em.optString("from_addr", ""));
                ecard.addView(Ui.label(a, "发件人"));
                ecard.addView(eFrom);
                EditText eTo = Ui.input(a, "多个收件人用逗号分隔", em.optString("to_addrs", ""));
                ecard.addView(Ui.label(a, "收件人"));
                ecard.addView(eTo);
                EditText ePrefix = Ui.input(a, "[PA Agent]", em.optString("subject_prefix", "[PA Agent]"));
                ecard.addView(Ui.label(a, "主题前缀"));
                ecard.addView(ePrefix);
                final TextView eStatus = Ui.text(a, "", 11, Ui.MUTED, false);
                java.util.function.Consumer<Boolean> saveEmail = (silent) -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("enabled", eEnabled.isChecked());
                        body.put("smtp_host", ConfigPages.str(eHost));
                        body.put("smtp_port", ConfigPages.integer(ePort, 465));
                        body.put("use_ssl", eSsl.isChecked());
                        body.put("use_starttls", eSsl.isChecked() ? false : eStartTls.isChecked());
                        body.put("username", ConfigPages.str(eUser));
                        if (!ConfigPages.str(ePwd).isEmpty()) body.put("password", ConfigPages.str(ePwd));
                        body.put("from_addr", ConfigPages.str(eFrom));
                        body.put("to_addrs", ConfigPages.str(eTo));
                        body.put("subject_prefix", ConfigPages.str(ePrefix));
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/email", body, new ApiClient.Callback() {
                        @Override public void onSuccess(JSONObject data) {
                            if (!silent) a.toast("邮箱设置已保存");
                        }
                        @Override public void onError(String error) {
                            eStatus.setTextColor(Ui.RED);
                            eStatus.setText("保存失败：" + error);
                        }
                    });
                };
                LinearLayout eRow = Ui.h(a);
                Button eSave = Ui.btn(a, "保存邮箱设置", 1);
                eSave.setOnClickListener(v -> saveEmail.accept(false));
                Button eTest = Ui.btn(a, "保存并发送测试邮件", 0);
                eTest.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("enabled", eEnabled.isChecked());
                        body.put("smtp_host", ConfigPages.str(eHost));
                        body.put("smtp_port", ConfigPages.integer(ePort, 465));
                        body.put("use_ssl", eSsl.isChecked());
                        body.put("use_starttls", eSsl.isChecked() ? false : eStartTls.isChecked());
                        body.put("username", ConfigPages.str(eUser));
                        if (!ConfigPages.str(ePwd).isEmpty()) body.put("password", ConfigPages.str(ePwd));
                        body.put("from_addr", ConfigPages.str(eFrom));
                        body.put("to_addrs", ConfigPages.str(eTo));
                        body.put("subject_prefix", ConfigPages.str(ePrefix));
                    } catch (Exception ignored) {
                    }
                    eStatus.setTextColor(Ui.MUTED);
                    eStatus.setText("正在保存并发送测试邮件…");
                    a.apiPost("/api/settings/email", body, new ApiClient.Callback() {
                        @Override public void onSuccess(JSONObject saved) {
                            a.apiPost("/api/email/test", new JSONObject(), new ApiClient.Callback() {
                                @Override public void onSuccess(JSONObject res) {
                                    eStatus.setTextColor(Ui.GREEN);
                                    eStatus.setText(res.optString("message", "测试邮件已发送"));
                                }
                                @Override public void onError(String error) {
                                    eStatus.setTextColor(Ui.RED);
                                    eStatus.setText("测试失败：" + error);
                                }
                            });
                        }
                        @Override public void onError(String error) {
                            eStatus.setTextColor(Ui.RED);
                            eStatus.setText("保存失败：" + error);
                        }
                    });
                });
                eRow.addView(eSave, Ui.weightParams(1f, 0));
                eRow.addView(eTest, Ui.weightParams(1f, 0));
                ecard.addView(eRow);
                ecard.addView(eStatus);
                ecard.addView(Ui.text(a, "QQ 邮箱需在账户设置开启 SMTP 并使用授权码；密码仅保存在本机 config/settings.json。", 10, Ui.MUTED, false));
                c.addView(ecard);
            }
            @Override public void onError(String error) {
                ConfigPages.showError(a, c, error);
            }
        });
    }

    // ── Display / decision flow / demo ──────────────────────────────────────
    public static void showDisplay(MainActivity a, LinearLayout c) {
        ConfigPages.loading(a, c, "正在读取显示配置…");
        a.apiGet("/api/settings", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                JSONObject g = data.optJSONObject("general");
                if (g == null) g = new JSONObject();
                c.removeAllViews();
                LinearLayout card = Ui.card(a);
                card.addView(Ui.section(a, "显示 / 决策树"));
                EditText warn = Ui.numberInput(a, "上下文警告阈值 %", String.valueOf(g.optDouble("context_warning_threshold_pct", 0)));
                EditText streamFont = Ui.numberInput(a, "实时窗口字号 pt", String.valueOf(g.optInt("stream_pane_font_pt", 11)));
                EditText seqFont = Ui.numberInput(a, "图表K线序号字号 pt", String.valueOf(g.optInt("chart_seq_label_font_pt", 11)));
                EditText playSec = Ui.numberInput(a, "决策树播放时长 秒", String.valueOf(g.optInt("decision_flow_play_seconds", 50)));
                EditText zoom = Ui.numberInput(a, "决策树默认缩放 %", String.valueOf(g.optInt("decision_flow_default_zoom_pct", 600)));
                card.addView(Ui.label(a, "上下文警告阈值（%）"));
                card.addView(warn);
                card.addView(Ui.label(a, "实时窗口字号（pt）"));
                card.addView(streamFont);
                card.addView(Ui.label(a, "图表 K 线序号字号（pt）"));
                card.addView(seqFont);
                card.addView(Ui.label(a, "决策树播放时长（秒）"));
                card.addView(playSec);
                card.addView(Ui.label(a, "决策树默认缩放（%）"));
                card.addView(zoom);
                Switch autoPlay = Ui.switchView(a, "决策树自动播放", g.optBoolean("decision_flow_auto_play", true));
                Switch autoResume = Ui.switchView(a, "分析完成后自动恢复实时更新", g.optBoolean("auto_resume_chart_after_analysis", false));
                Switch cancelRetry = Ui.switchView(a, "重试后取消持续跟踪分析", g.optBoolean("cancel_keep_analysis_on_retry", false));
                card.addView(autoPlay);
                card.addView(autoResume);
                card.addView(cancelRetry);
                Button save = Ui.btn(a, "保存显示配置", 1);
                save.setOnClickListener(v -> {
                    JSONObject body = new JSONObject();
                    try {
                        body.put("context_warning_threshold_pct", ConfigPages.num(warn, 99999999.0));
                        body.put("stream_pane_font_pt", ConfigPages.integer(streamFont, 11));
                        body.put("chart_seq_label_font_pt", ConfigPages.integer(seqFont, 11));
                        body.put("decision_flow_play_seconds", ConfigPages.integer(playSec, 50));
                        body.put("decision_flow_default_zoom_pct", ConfigPages.integer(zoom, 600));
                        body.put("decision_flow_auto_play", autoPlay.isChecked());
                        body.put("auto_resume_chart_after_analysis", autoResume.isChecked());
                        body.put("cancel_keep_analysis_on_retry", cancelRetry.isChecked());
                    } catch (Exception ignored) {
                    }
                    a.apiPost("/api/settings/general", body, Pages.actionCb(a, "显示配置已保存", null));
                });
                card.addView(save);
                c.addView(card);

                LinearLayout demo = Ui.card(a);
                demo.addView(Ui.section(a, "演示模式"));
                demo.addView(Ui.text(a, "桌面端支持历史记录回放；移动端当前保留入口，回放请在桌面端使用。", 11, Ui.MUTED, false));
                Button manual = Ui.btn(a, "手动选择记录…", 0);
                manual.setOnClickListener(v -> a.toast("演示回放请在桌面端使用"));
                Button random = Ui.btn(a, "自动随机记录", 0);
                random.setOnClickListener(v -> a.toast("演示回放请在桌面端使用"));
                Button exit = Ui.btn(a, "退出演示模式", 2);
                exit.setOnClickListener(v -> a.toast("当前不在演示模式"));
                demo.addView(manual);
                demo.addView(random);
                demo.addView(exit);
                c.addView(demo);
            }
            @Override public void onError(String error) {
                ConfigPages.showError(a, c, error);
            }
        });
    }

    // ── Fetch data / submit analysis ────────────────────────────────────────
    public static void showAnalysis(MainActivity a, LinearLayout c) {
        c.removeAllViews();
        final List<String> sourceKinds = new ArrayList<>();
        final List<String> sourceLabels = new ArrayList<>();

        LinearLayout fetchCard = Ui.card(a);
        fetchCard.addView(Ui.section(a, "1 · 获取行情数据"));
        fetchCard.addView(Ui.label(a, "数据源"));
        Spinner sourceSpin = Ui.spinner(a, sourceLabels.isEmpty() ? Arrays.asList("加载中…") : sourceLabels);
        fetchCard.addView(sourceSpin);
        LinearLayout selRow = Ui.h(a);
        LinearLayout symBox = Ui.v(a);
        symBox.addView(Ui.label(a, "币种（下拉）"));
        Spinner symSpin = Ui.spinner(a, Arrays.asList("BTCUSDT"));
        symBox.addView(symSpin);
        LinearLayout tfBox = Ui.v(a);
        tfBox.addView(Ui.label(a, "周期"));
        Spinner tfSpin = Ui.spinner(a, Arrays.asList("1m", "5m", "15m", "1h", "4h", "1d"));
        tfSpin.setSelection(2);
        tfBox.addView(tfSpin);
        selRow.addView(symBox, Ui.weightParams(1.5f, 0));
        selRow.addView(tfBox, Ui.weightParams(1f, 0));
        fetchCard.addView(selRow);
        EditText bars = Ui.numberInput(a, "K线数量", "100");
        fetchCard.addView(Ui.label(a, "K线数量（根）"));
        fetchCard.addView(bars);
        Button fetchBtn = Ui.btn(a, "获取数据", 1);
        fetchCard.addView(fetchBtn);
        final TextView preview = Ui.text(a, "", 11, Ui.MUTED, false);
        preview.setPadding(0, Ui.dp(a, 6), 0, 0);
        fetchCard.addView(preview);
        c.addView(fetchCard);

        LinearLayout submitCard = Ui.card(a);
        submitCard.addView(Ui.section(a, "2 · 提交 AI 分析"));
        Button submitBtn = Ui.btn(a, "提交分析（异步）", 1);
        submitBtn.setEnabled(false);
        submitCard.addView(submitBtn);
        final TextView status = Ui.text(a, "先获取数据，再提交分析", 11, Ui.MUTED, false);
        status.setPadding(0, Ui.dp(a, 6), 0, 0);
        submitCard.addView(status);
        final TextView resultView = Ui.text(a, "", 11, Ui.TEXT, false);
        resultView.setPadding(0, Ui.dp(a, 6), 0, 0);
        submitCard.addView(resultView);
        final Button orderBtn = Ui.btn(a, "按方案下单（确认）", 2);
        orderBtn.setVisibility(View.GONE);
        submitCard.addView(orderBtn);
        final JSONObject[] lastDecision = {null};
        final String[] lastMarket = {"", ""};
        resumeAnalysis(a, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket);
        orderBtn.setOnClickListener(v -> {
            if (lastDecision[0] == null) return;
            a.confirm("确认按方案下单", "将按最近分析方案执行下单（复用白名单、风控、置信度校验与保护单）。确定吗？", () -> {
                JSONObject body = new JSONObject();
                try {
                    body.put("symbol", lastMarket[0]);
                    body.put("timeframe", lastMarket[1]);
                    body.put("decision", lastDecision[0]);
                } catch (Exception ignored) {
                }
                Pages.postAction(a, "/api/order/from_analysis", body, "下单结果", () -> {
                    orderBtn.setVisibility(View.GONE);
                });
            });
        });
        c.addView(submitCard);

        final boolean[] loadingSources = {false};
        final boolean[] suppressSource = {false};
        final String[] currentSource = {"binance_futures"};

        Runnable loadSymbols = () -> {
            String src = currentSource[0];
            a.apiGet("/api/market/symbols?source=" + src, new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    JSONArray arr = data.optJSONArray("symbols");
                    List<String> items = new ArrayList<>();
                    if (arr != null) for (int i = 0; i < arr.length(); i++) items.add(arr.optString(i));
                    if (items.isEmpty()) items.add(data.optString("symbol", "BTCUSDT"));
                    ConfigPages.setSpinner(symSpin, items);
                    String def = "BTCUSDT";
                    for (int i = 0; i < items.size(); i++) {
                        if (items.get(i).equalsIgnoreCase(def)) {
                            symSpin.setSelection(i);
                            break;
                        }
                    }
                }
                @Override public void onError(String error) {
                    a.toast("获取品种失败：" + error);
                }
            });
        };

        sourceSpin.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(android.widget.AdapterView<?> parent, View view, int position, long id) {
                if (suppressSource[0] || position < 0 || position >= sourceKinds.size()) return;
                currentSource[0] = sourceKinds.get(position);
                loadSymbols.run();
            }
            @Override public void onNothingSelected(android.widget.AdapterView<?> parent) {
            }
        });

        fetchBtn.setOnClickListener(v -> {
            if (sourceKinds.isEmpty() || symSpin.getSelectedItem() == null) {
                a.toast("数据源/品种尚未加载");
                return;
            }
            String sym = String.valueOf(symSpin.getSelectedItem());
            String tf = String.valueOf(tfSpin.getSelectedItem());
            int n = ConfigPages.integer(bars, 100);
            JSONObject body = new JSONObject();
            try {
                body.put("source", currentSource[0]);
                body.put("symbol", sym);
                body.put("timeframe", tf);
                body.put("bars", n);
            } catch (Exception ignored) {
            }
            fetchBtn.setEnabled(false);
            preview.setTextColor(Ui.MUTED);
            preview.setText("正在获取行情数据…");
            a.apiPost("/api/market/fetch", body, new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    fetchBtn.setEnabled(true);
                    submitBtn.setEnabled(true);
                    preview.setTextColor(Ui.TEXT);
                    String p = "已获取 " + data.optInt("bars", n) + " 根 · " + data.optString("symbol", sym) + " " + data.optString("timeframe", tf)
                            + "\n最新价 " + data.optDouble("latest_price", 0)
                            + "　EMA20 " + data.optDouble("ema20", 0)
                            + "\nATR14 " + data.optDouble("atr14", 0)
                            + "　K线时间 " + data.optString("last_bar_time", "");
                    preview.setText(p);
                    status.setTextColor(Ui.MUTED);
                    status.setText("数据已就绪，可提交分析");
                }
                @Override public void onError(String error) {
                    fetchBtn.setEnabled(true);
                    preview.setTextColor(Ui.RED);
                    preview.setText("获取失败：" + error);
                }
            });
        });

        submitBtn.setOnClickListener(v -> {
            if (sourceKinds.isEmpty() || symSpin.getSelectedItem() == null) return;
            String sym = String.valueOf(symSpin.getSelectedItem());
            String tf = String.valueOf(tfSpin.getSelectedItem());
            int n = ConfigPages.integer(bars, 100);
            JSONObject body = new JSONObject();
            try {
                body.put("source", currentSource[0]);
                body.put("symbol", sym);
                body.put("timeframe", tf);
                body.put("bars", n);
            } catch (Exception ignored) {
            }
            submitBtn.setEnabled(false);
            status.setTextColor(Ui.MUTED);
            status.setText("正在提交分析任务…");
            resultView.setText("");
            a.apiPost("/api/analysis/submit", body, new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    if (!data.optBoolean("ok", false)) {
                        submitBtn.setEnabled(true);
                        status.setTextColor(Ui.YELLOW);
                        status.setText(data.optString("error", "提交失败"));
                        return;
                    }
                    String jobId = data.optString("job_id", "");
                    a.api.saveAnalysisJobId(jobId);
                    lastMarket[0] = sym;
                    lastMarket[1] = tf;
                    status.setText("排队中…");
                    pollJob(a, jobId, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket, 0);
                }
                @Override public void onError(String error) {
                    submitBtn.setEnabled(true);
                    status.setTextColor(Ui.RED);
                    status.setText("提交失败：" + error);
                }
            });
        });

        // load sources
        a.apiGet("/api/market/sources", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                JSONArray arr = data.optJSONArray("sources");
                sourceKinds.clear();
                sourceLabels.clear();
                if (arr != null) {
                    for (int i = 0; i < arr.length(); i++) {
                        JSONObject s = arr.optJSONObject(i);
                        if (s == null) continue;
                        sourceKinds.add(s.optString("kind", "binance_futures"));
                        sourceLabels.add(s.optString("label", s.optString("kind", "")));
                    }
                }
                if (sourceKinds.isEmpty()) {
                    sourceKinds.add("binance_futures");
                    sourceLabels.add("币安合约（直连）");
                }
                suppressSource[0] = true;
                ConfigPages.setSpinner(sourceSpin, sourceLabels);
                int defIdx = 0;
                for (int i = 0; i < sourceKinds.size(); i++) {
                    if ("binance_futures".equals(sourceKinds.get(i))) { defIdx = i; break; }
                }
                sourceSpin.setSelection(defIdx);
                currentSource[0] = sourceKinds.get(defIdx);
                suppressSource[0] = false;
                loadSymbols.run();
            }
            @Override public void onError(String error) {
                ConfigPages.setSpinner(sourceSpin, Arrays.asList("币安合约（直连）"));
                sourceKinds.add("binance_futures");
                sourceLabels.add("币安合约（直连）");
                currentSource[0] = "binance_futures";
                loadSymbols.run();
            }
        });
    }

    private static void resumeAnalysis(MainActivity a, TextView status, TextView resultView, Button submitBtn, Button orderBtn, JSONObject[] lastDecision, String[] lastMarket) {
        String jobId = a.api.getLastAnalysisJobId().trim();
        if (jobId.isEmpty()) return;
        status.setTextColor(Ui.MUTED);
        status.setText("正在恢复上次分析状态…");
        a.apiGet("/api/analysis/status?job_id=" + jobId, new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                if (!data.optBoolean("ok", false)) {
                    a.api.clearAnalysisJobId();
                    submitBtn.setEnabled(true);
                    status.setTextColor(Ui.MUTED);
                    status.setText("先获取数据，再提交分析");
                    return;
                }
                String st = data.optString("status", "");
                if ("done".equals(st)) {
                    renderAnalysisResult(data, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket);
                    return;
                }
                if ("error".equals(st)) {
                    submitBtn.setEnabled(true);
                    status.setTextColor(Ui.RED);
                    status.setText("分析失败：" + data.optString("error", ""));
                    return;
                }
                submitBtn.setEnabled(false);
                status.setTextColor(Ui.MUTED);
                status.setText(data.optString("stage", "运行中") + "（" + st + "）…");
                pollJob(a, jobId, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket, 0);
            }
            @Override public void onError(String error) {
                status.setTextColor(Ui.MUTED);
                status.setText("恢复分析状态失败：" + error);
            }
        });
    }

    private static void renderAnalysisResult(JSONObject data, TextView status, TextView resultView, Button submitBtn, Button orderBtn, JSONObject[] lastDecision, String[] lastMarket) {
        submitBtn.setEnabled(true);
        status.setTextColor(Ui.GREEN);
        status.setText("分析完成");
        JSONObject result = data.optJSONObject("result");
        if (result == null) {
            resultView.setTextColor(Ui.MUTED);
            resultView.setText("已完成，但未返回结果");
            return;
        }
        if (!field(result, "symbol", "").isEmpty()) lastMarket[0] = result.optString("symbol", lastMarket[0]);
        if (!field(result, "timeframe", "").isEmpty()) lastMarket[1] = result.optString("timeframe", lastMarket[1]);
        JSONObject decWrap = result.optJSONObject("stage2_decision");
        JSONObject dec = decWrap == null ? null : decWrap.optJSONObject("decision");
        lastDecision[0] = dec == null ? decWrap : dec;
        StringBuilder sb = new StringBuilder();
        if (dec != null) {
            String dir = field(dec, "order_direction", "—");
            String otype = field(dec, "order_type", "不下单");
            boolean tradable = !"不下单".equals(otype) && !"—".equals(dir);
            sb.append("方向/类型：").append(dir).append(" · ").append(otype);
            sb.append("\n交易置信度：").append(dec.optInt("trade_confidence", 0))
                    .append(" · 诊断置信度：").append(dec.optInt("diagnosis_confidence", 0));
            sb.append("\n入场：").append(price(dec, "entry_price"))
                    .append("　止损：").append(price(dec, "stop_loss_price"));
            sb.append("\nTP1：").append(price(dec, "take_profit_price"))
                    .append("　TP2：").append(price(dec, "take_profit_price_2"));
            String reason = field(dec, "reasoning", "");
            if (!reason.isEmpty()) {
                if (reason.length() > 320) reason = reason.substring(0, 320) + "…";
                sb.append("\n理由：").append(reason);
            }
            orderBtn.setVisibility(tradable ? View.VISIBLE : View.GONE);
        } else {
            sb.append(decWrap == null ? result.toString() : decWrap.toString());
            orderBtn.setVisibility(View.GONE);
        }
        resultView.setTextColor(Ui.TEXT);
        resultView.setText(sb.toString());
    }

    private static String field(JSONObject o, String key, String fallback) {
        if (o == null || o.isNull(key)) return fallback;
        String v = o.optString(key, "");
        return v == null || v.isEmpty() || "null".equals(v) ? fallback : v;
    }

    private static String price(JSONObject o, String key) {
        if (o == null || o.isNull(key)) return "—";
        double v = o.optDouble(key, 0);
        return v > 0 ? String.valueOf(v) : "—";
    }

    private static void pollJob(MainActivity a, String jobId, TextView status, TextView resultView, Button submitBtn, Button orderBtn, JSONObject[] lastDecision, String[] lastMarket, int attempt) {
        Handler main = new Handler(Looper.getMainLooper());
        main.postDelayed(() -> {
            if (status.getParent() == null) return; // page left
            a.apiGet("/api/analysis/status?job_id=" + jobId, new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    if (!data.optBoolean("ok", false)) {
                        submitBtn.setEnabled(true);
                        status.setTextColor(Ui.RED);
                        status.setText(data.optString("error", "任务查询失败"));
                        return;
                    }
                    String st = data.optString("status", "");
                    String stage = data.optString("stage", "");
                    if ("done".equals(st)) {
                        renderAnalysisResult(data, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket);
                    } else if ("error".equals(st)) {
                        submitBtn.setEnabled(true);
                        status.setTextColor(Ui.RED);
                        status.setText("分析失败：" + data.optString("error", ""));
                    } else {
                        status.setTextColor(Ui.MUTED);
                        status.setText(stage + "（" + st + "）…");
                        if (attempt < 240) pollJob(a, jobId, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket, attempt + 1);
                    }
                }
                @Override public void onError(String error) {
                    if (attempt < 60) {
                        pollJob(a, jobId, status, resultView, submitBtn, orderBtn, lastDecision, lastMarket, attempt + 1);
                    } else {
                        submitBtn.setEnabled(true);
                        status.setTextColor(Ui.RED);
                        status.setText("查询失败：" + error);
                    }
                }
            });
        }, 1500);
    }
}
