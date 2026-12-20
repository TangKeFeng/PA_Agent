package com.myok.pacontrol;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class ApiClient {
    private static final String PREFS = "pa_control";
    public static final String DEFAULT_BASE = "http://43.167.207.99/pa";
    public static final String SE_AUTH_USER = "pa";

    public static class ApiException extends Exception {
        public final int status;
        public ApiException(int status, String message) {
            super(message);
            this.status = status;
        }
    }

    public interface Callback {
        void onSuccess(JSONObject data);
        void onError(String error);
    }

    private final SharedPreferences prefs;
    private final ExecutorService pool = Executors.newCachedThreadPool();
    private final Handler main = new Handler(Looper.getMainLooper());

    public ApiClient(Context ctx) {
        prefs = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public String getBase() {
        String v = prefs.getString("base", DEFAULT_BASE);
        return v == null || v.trim().isEmpty() ? DEFAULT_BASE : v.trim();
    }

    public String getToken() {
        String v = prefs.getString("token", "");
        return v == null ? "" : v.trim();
    }

    public String getSeBaseOverride() {
        String v = prefs.getString("se_base", "");
        return v == null ? "" : v.trim();
    }

    public String getSeBase() {
        String override = getSeBaseOverride();
        if (!override.isEmpty()) return withSlash(override);
        String base = getBase();
        if (base.endsWith("/pa")) base = base.substring(0, base.length() - 3);
        else if (base.endsWith("/pa/")) base = base.substring(0, base.length() - 4);
        return withSlash(base + "/se");
    }

    public void saveSeBase(String seBase) {
        prefs.edit().putString("se_base", seBase == null ? "" : seBase.trim()).apply();
    }

    private static String withSlash(String url) {
        String s = url == null ? "" : url.trim();
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        return s + "/";
    }

    public void saveConnection(String base, String token) {
        String b = base == null ? "" : base.trim();
        while (b.endsWith("/")) b = b.substring(0, b.length() - 1);
        prefs.edit().putString("base", b.isEmpty() ? DEFAULT_BASE : b)
                .putString("token", token == null ? "" : token.trim()).apply();
    }

    public boolean hasConnection() {
        return !getToken().isEmpty();
    }

    public String getLastAnalysisJobId() {
        return prefs.getString("analysis_job_id", "");
    }

    public void saveAnalysisJobId(String jobId) {
        prefs.edit().putString("analysis_job_id", jobId == null ? "" : jobId.trim()).apply();
    }

    public void clearAnalysisJobId() {
        prefs.edit().remove("analysis_job_id").apply();
    }

    public void get(String path, Callback cb) {
        runAsync(() -> request("GET", path, null), cb);
    }

    public void post(String path, JSONObject body, Callback cb) {
        runAsync(() -> request("POST", path, body == null ? new JSONObject() : body), cb);
    }

    private void runAsync(ThrowingSupplier supplier, Callback cb) {
        pool.execute(() -> {
            try {
                JSONObject data = supplier.get();
                main.post(() -> cb.onSuccess(data));
            } catch (Exception e) {
                String msg = e.getMessage() == null ? e.toString() : e.getMessage();
                main.post(() -> cb.onError(msg));
            }
        });
    }

    private interface ThrowingSupplier {
        JSONObject get() throws Exception;
    }

    private JSONObject request(String method, String path, JSONObject body) throws Exception {
        String base = getBase();
        if (path.startsWith("/")) path = path.substring(1);
        URL url = new URL(base + "/" + path);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(method.equals("GET") ? 45000 : 180000);
        conn.setRequestMethod(method);
        conn.setRequestProperty("Accept", "application/json");
        conn.setRequestProperty("X-Dash-Token", getToken());
        if (body != null) {
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(bytes);
            }
        }
        int code = conn.getResponseCode();
        InputStream is = code >= 200 && code < 400 ? conn.getInputStream() : conn.getErrorStream();
        StringBuilder sb = new StringBuilder();
        if (is != null) {
            try (BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8))) {
                String line;
                while ((line = br.readLine()) != null) sb.append(line).append('\n');
            }
        }
        conn.disconnect();
        String text = sb.toString().trim();
        JSONObject json = null;
        if (!text.isEmpty()) {
            try {
                json = new JSONObject(text);
            } catch (Exception ignored) {
                // non-JSON response
            }
        }
        if (code < 200 || code >= 400) {
            String err = json != null ? json.optString("error", json.optString("message", text)) : text;
            if (err == null || err.isEmpty()) err = "HTTP " + code;
            throw new ApiException(code, err);
        }
        if (json == null) throw new Exception("接口返回非 JSON：" + text.substring(0, Math.min(120, text.length())));
        return json;
    }
}
