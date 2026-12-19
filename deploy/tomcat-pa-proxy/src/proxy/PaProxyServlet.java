package proxy;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Collections;
import java.util.Locale;
import java.util.Set;
import javax.servlet.ServletException;
import javax.servlet.http.HttpServlet;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;

/** 将 /pa/* 反向代理到本机 PA mobile_dashboard（默认 127.0.0.1:8899）。 */
public class PaProxyServlet extends HttpServlet {
    private static final Set<String> FORWARD_HEADERS = Set.of(
            "accept", "content-type", "x-dash-token", "authorization", "user-agent"
    );
    private static final Set<String> RESPONSE_HEADERS = Set.of(
            "content-type", "content-disposition", "cache-control"
    );
    private String targetBase;

    @Override
    public void init() {
        targetBase = getServletContext().getInitParameter("targetBase");
        if (targetBase == null || targetBase.isBlank()) {
            targetBase = "http://127.0.0.1:8899";
        }
    }

    @Override
    protected void service(HttpServletRequest req, HttpServletResponse resp)
            throws ServletException, IOException {
        String path = req.getPathInfo();
        if (path == null || path.isEmpty()) path = "/";
        String query = req.getQueryString();
        String target = targetBase + path + (query == null || query.isEmpty() ? "" : "?" + query);
        HttpURLConnection conn = (HttpURLConnection) new URL(target).openConnection();
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(180000);
        conn.setRequestMethod(req.getMethod());

        for (String name : Collections.list(req.getHeaderNames())) {
            if (FORWARD_HEADERS.contains(name.toLowerCase(Locale.ROOT))) {
                conn.setRequestProperty(name, req.getHeader(name));
            }
        }

        long len = req.getContentLengthLong();
        boolean hasBody = len > 0 || "POST".equalsIgnoreCase(req.getMethod())
                || "PUT".equalsIgnoreCase(req.getMethod()) || "PATCH".equalsIgnoreCase(req.getMethod());
        if (hasBody) {
            conn.setDoOutput(true);
            if (len > 0) conn.setFixedLengthStreamingMode(len);
            try (InputStream in = req.getInputStream(); OutputStream out = conn.getOutputStream()) {
                copy(in, out);
            }
        }

        int code = conn.getResponseCode();
        resp.setStatus(code);
        for (String name : conn.getHeaderFields().keySet()) {
            if (name != null && RESPONSE_HEADERS.contains(name.toLowerCase(Locale.ROOT))) {
                resp.setHeader(name, conn.getHeaderField(name));
            }
        }
        if (resp.getHeader("Cache-Control") == null) resp.setHeader("Cache-Control", "no-store");

        InputStream body = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
        if (body != null) {
            try (InputStream in = body; OutputStream out = resp.getOutputStream()) {
                copy(in, out);
                out.flush();
            }
        } else {
            resp.setContentLength(0);
        }
        conn.disconnect();
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) != -1) {
            out.write(buf, 0, n);
        }
    }
}
