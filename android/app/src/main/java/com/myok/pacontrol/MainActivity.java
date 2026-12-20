package com.myok.pacontrol;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.HttpAuthHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

public class MainActivity extends Activity {
    public ApiClient api;
    private Handler handler;
    private LinearLayout root;
    private LinearLayout toolbar;
    private TextView toolbarTitle;
    private TextView toolbarSub;
    private ScrollView scroll;
    public LinearLayout content;
    private LinearLayout navBar;
    private FrameLayout bodyHost;
    private WebView seWeb;
    private String seLoadedUrl = null;
    private final String[] navKeys = {"home", "trade", "strategy", "se", "settings"};
    private final String[] navLabels = {"总览", "交易", "策略", "SE", "设置"};
    private final TextView[] navViews = new TextView[5];
    public String currentTab = "home";
    public String subpage = null;
    private String subpageReturnTab = "home";
    private boolean loading = false;
    private final Runnable pollRunnable = new Runnable() {
        @Override
        public void run() {
            if (!"home".equals(currentTab) && !"strategy".equals(currentTab)) return;
            if (subpage != null) return;
            handler.removeCallbacks(this);
            handler.postDelayed(this, 5000);
            refreshTab(false);
        }
    };

    private void schedulePoll(long delayMs) {
        if (handler == null) return;
        handler.removeCallbacks(pollRunnable);
        if (api.hasConnection() && ("home".equals(currentTab) || "strategy".equals(currentTab)) && subpage == null) {
            handler.postDelayed(pollRunnable, delayMs);
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Window w = getWindow();
        w.setStatusBarColor(Ui.BG);
        w.setNavigationBarColor(Ui.BG);
        w.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        api = new ApiClient(this);
        handler = new Handler(Looper.getMainLooper());
        root = Ui.v(this);
        root.setBackgroundColor(Ui.BG);
        setContentView(root);
        if (!api.hasConnection()) {
            showLogin();
        } else {
            buildShell();
            showTab("home");
        }
    }

    private void showLogin() {
        handler.removeCallbacks(pollRunnable);
        root.removeAllViews();
        LinearLayout top = Ui.v(this);
        int pad = Ui.dp(this, 18);
        top.setPadding(pad, Ui.dp(this, 36), pad, pad);
        TextView title = Ui.text(this, "PA Control", 26, Ui.TEXT, true);
        top.addView(title);
        TextView sub = Ui.text(this, "PA Agent 手机控制台 · 原生 Android", 12, Ui.MUTED, false);
        sub.setPadding(0, Ui.dp(this, 4), 0, Ui.dp(this, 18));
        top.addView(sub);
        top.addView(Ui.label(this, "服务器地址"));
        EditText base = Ui.input(this, ApiClient.DEFAULT_BASE, api.getBase());
        top.addView(base);
        top.addView(Ui.label(this, "访问口令 Token"));
        EditText token = Ui.input(this, "粘贴 Token", api.getToken());
        token.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        top.addView(token);
        TextView msg = Ui.text(this, "", 12, Ui.RED, false);
        msg.setPadding(0, Ui.dp(this, 6), 0, Ui.dp(this, 8));
        top.addView(msg);
        android.widget.Button connect = Ui.btn(this, "保存并连接", 1);
        connect.setOnClickListener(v -> {
            String b = base.getText().toString().trim();
            String t = token.getText().toString().trim();
            if (t.isEmpty()) {
                msg.setText("请填写 Token");
                return;
            }
            api.saveConnection(b, t);
            connect.setEnabled(false);
            msg.setTextColor(Ui.MUTED);
            msg.setText("正在连接…");
            api.get("/api/control/state", new ApiClient.Callback() {
                @Override public void onSuccess(JSONObject data) {
                    msg.setTextColor(Ui.GREEN);
                    msg.setText("连接成功");
                    buildShell();
                    showTab("home");
                }
                @Override public void onError(String error) {
                    connect.setEnabled(true);
                    msg.setTextColor(Ui.RED);
                    msg.setText("连接失败：" + error);
                }
            });
        });
        top.addView(connect);
        root.addView(top);
    }

    private void buildShell() {
        if (seWeb != null) {
            seWeb.loadUrl("about:blank");
            seWeb.destroy();
            seWeb = null;
            seLoadedUrl = null;
        }
        root.removeAllViews();
        toolbar = Ui.h(this);
        toolbar.setBackgroundColor(Ui.CARD);
        toolbar.setPadding(Ui.dp(this, 10), Ui.dp(this, 8), Ui.dp(this, 10), Ui.dp(this, 8));
        final TextView back = Ui.text(this, "‹ 返回", 14, Ui.BLUE_TEXT, true);
        back.setPadding(Ui.dp(this, 4), Ui.dp(this, 6), Ui.dp(this, 10), Ui.dp(this, 6));
        back.setOnClickListener(v -> backPressed());
        toolbar.addView(back);
        LinearLayout titles = Ui.v(this);
        toolbarTitle = Ui.text(this, "总览", 17, Ui.TEXT, true);
        toolbarSub = Ui.text(this, "", 10, Ui.MUTED, false);
        titles.addView(toolbarTitle);
        titles.addView(toolbarSub);
        toolbar.addView(titles, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        final TextView refresh = Ui.text(this, "刷新", 13, Ui.BLUE_TEXT, true);
        refresh.setPadding(Ui.dp(this, 10), Ui.dp(this, 6), Ui.dp(this, 4), Ui.dp(this, 6));
        refresh.setOnClickListener(v -> {
            if ("se".equals(currentTab)) {
                if (seWeb != null) {
                    String url = api.getSeBase();
                    if (!url.equals(seLoadedUrl)) {
                        seLoadedUrl = url;
                        seWeb.loadUrl(url);
                    } else {
                        seWeb.reload();
                    }
                }
                return;
            }
            if (subpage != null) openSubpage(subpage);
            else refreshTab(true);
        });
        toolbar.addView(refresh);
        root.addView(toolbar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Ui.BG);
        content = Ui.v(this);
        content.setPadding(Ui.dp(this, 10), Ui.dp(this, 8), Ui.dp(this, 10), Ui.dp(this, 24));
        scroll.addView(content);
        bodyHost = new FrameLayout(this);
        bodyHost.addView(scroll, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setupSeWeb();
        root.addView(bodyHost, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        navBar = Ui.h(this);
        navBar.setBackgroundColor(Ui.CARD);
        navBar.setPadding(0, Ui.dp(this, 4), 0, Ui.dp(this, 6));
        for (int i = 0; i < navKeys.length; i++) {
            final String key = navKeys[i];
            TextView tv = Ui.text(this, navLabels[i], 12, Ui.DIM, true);
            tv.setGravity(Gravity.CENTER);
            tv.setPadding(0, Ui.dp(this, 8), 0, Ui.dp(this, 8));
            tv.setOnClickListener(v -> showTab(key));
            navViews[i] = tv;
            navBar.addView(tv, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        root.addView(navBar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
    }

    private void setupSeWeb() {
        seWeb = new WebView(this);
        seWeb.setBackgroundColor(Ui.BG);
        seWeb.setVisibility(View.GONE);
        WebSettings ws = seWeb.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(false);
        ws.setBuiltInZoomControls(false);
        ws.setDisplayZoomControls(false);
        seWeb.setWebChromeClient(new WebChromeClient());
        seWeb.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedHttpAuthRequest(WebView view, HttpAuthHandler handler,
                                                  String host, String realm) {
                handler.proceed(ApiClient.SE_AUTH_USER, api.getToken());
            }
        });
        bodyHost.addView(seWeb, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    }

    private void showSeWeb() {
        if (scroll != null) scroll.setVisibility(View.GONE);
        if (seWeb == null) return;
        seWeb.setVisibility(View.VISIBLE);
        String url = api.getSeBase();
        if (!url.equals(seLoadedUrl)) {
            seLoadedUrl = url;
            seWeb.loadUrl(url);
        }
    }

    private void showScroll() {
        if (seWeb != null) seWeb.setVisibility(View.GONE);
        if (scroll != null) scroll.setVisibility(View.VISIBLE);
    }

    public void showTab(String tab) {
        currentTab = tab;
        subpage = null;
        handler.removeCallbacks(pollRunnable);
        for (int i = 0; i < navViews.length; i++) {
            boolean on = navKeys[i].equals(tab);
            navViews[i].setTextColor(on ? Ui.BLUE_TEXT : Ui.DIM);
        }
        updateHeader();
        if ("se".equals(tab)) {
            content.removeAllViews();
            showSeWeb();
            loading = false;
            return;
        }
        showScroll();
        if ("settings".equals(tab)) {
            content.removeAllViews();
            Pages.showSettings(this, content);
            loading = false;
            return;
        }
        refreshTab(true);
        schedulePoll(5000);
    }

    public void openSubpage(String key) {
        if (subpage == null) subpageReturnTab = currentTab;
        subpage = key;
        handler.removeCallbacks(pollRunnable);
        updateHeader();
        content.removeAllViews();
        switch (key) {
            case "exchange": Pages.showExchange(this, content); break;
            case "model": Pages.showAiModel(this, content); break;
            case "pnl": Pages.showPnl(this, content); break;
            case "general": Pages.showGeneral(this, content); break;
            case "display": Pages.showDisplay(this, content); break;
            case "analysis": Pages.showAnalysis(this, content); break;
            case "connection": Pages.showConnection(this, content); break;
            default: Pages.showSettings(this, content); break;
        }
    }

    private void updateHeader() {
        if (toolbar == null) return;
        String t = "总览";
        if ("trade".equals(currentTab)) t = "交易";
        else if ("strategy".equals(currentTab)) t = "策略";
        else if ("se".equals(currentTab)) t = "SE 实时";
        else if ("settings".equals(currentTab)) t = "设置";
        if (subpage != null) {
            switch (subpage) {
                case "exchange": t = "交易所设置"; break;
                case "model": t = "AI 模型配置"; break;
                case "pnl": t = "盈亏统计"; break;
                case "general": t = "通用与通知"; break;
                case "display": t = "显示 / 决策树 / 演示"; break;
                case "analysis": t = "获取数据 / 提交分析"; break;
                case "connection": t = "连接配置"; break;
                default: break;
            }
        }
        toolbarTitle.setText(t);
        toolbarSub.setText(subpage == null ? "PA Control · " + api.getBase() : "PA Control");
    }

    public void backPressed() {
        if ("se".equals(currentTab) && seWeb != null && seWeb.canGoBack()) {
            seWeb.goBack();
            return;
        }
        if (subpage != null) {
            showTab(subpageReturnTab == null ? "settings" : subpageReturnTab);
        } else if (!"home".equals(currentTab)) {
            showTab("home");
        } else {
            finish();
        }
    }

    @Override
    public void onBackPressed() {
        if (subpage != null || !"home".equals(currentTab)) {
            backPressed();
        } else {
            super.onBackPressed();
        }
    }

    public void refreshTab(boolean showLoading) {
        if ("settings".equals(currentTab) || subpage != null) return;
        if (loading) return;
        if (showLoading) {
            loading = false;
            content.removeAllViews();
            content.addView(Ui.text(this, "加载中…", 13, Ui.MUTED, false));
        }
        final String tab = currentTab;
        loading = true;
        api.get("/api/control/state", new ApiClient.Callback() {
            @Override public void onSuccess(JSONObject data) {
                if (!tab.equals(currentTab) || subpage != null) {
                    loading = false;
                    return;
                }
                final String tsText = "更新 " + data.optString("ts", "") + " · 5秒轮询";
                if ("home".equals(tab)) {
                    final JSONObject stateData = data;
                    api.get("/api/pnl", new ApiClient.Callback() {
                        @Override public void onSuccess(JSONObject pnl) {
                            loading = false;
                            if (!tab.equals(currentTab) || subpage != null) return;
                            content.removeAllViews();
                            Pages.showHome(MainActivity.this, content, stateData, pnl);
                            toolbarSub.setText(tsText);
                        }
                        @Override public void onError(String error) {
                            loading = false;
                            if (!tab.equals(currentTab) || subpage != null) return;
                            content.removeAllViews();
                            Pages.showHome(MainActivity.this, content, stateData, new JSONObject());
                            toolbarSub.setText(tsText);
                        }
                    });
                    return;
                }
                loading = false;
                content.removeAllViews();
                if ("trade".equals(tab)) Pages.showTrade(MainActivity.this, content, data);
                else if ("strategy".equals(tab)) Pages.showStrategy(MainActivity.this, content, data);
                toolbarSub.setText(tsText);
            }
            @Override public void onError(String error) {
                loading = false;
                content.removeAllViews();
                content.addView(Ui.text(MainActivity.this, "加载失败：" + error, 13, Ui.RED, false));
                android.widget.Button retry = Ui.btn(MainActivity.this, "重试", 1);
                retry.setOnClickListener(v -> refreshTab(true));
                LinearLayout.LayoutParams lp = Ui.matchParams(MainActivity.this, 8);
                lp.topMargin = Ui.dp(MainActivity.this, 10);
                content.addView(retry, lp);
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        schedulePoll(5000);
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(pollRunnable);
        if (seWeb != null) {
            seWeb.loadUrl("about:blank");
            seWeb.destroy();
            seWeb = null;
            seLoadedUrl = null;
        }
        super.onDestroy();
    }

    public void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_SHORT).show();
    }

    public void confirm(String title, String msg, Runnable onYes) {
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(msg)
                .setNegativeButton("取消", null)
                .setPositiveButton("确认", (d, w) -> onYes.run())
                .show();
    }

    public void apiGet(String path, ApiClient.Callback cb) {
        api.get(path, cb);
    }

    public void apiPost(String path, JSONObject body, ApiClient.Callback cb) {
        api.post(path, body, cb);
    }
}
