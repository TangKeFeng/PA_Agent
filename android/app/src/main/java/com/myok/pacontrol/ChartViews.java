package com.myok.pacontrol;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

import java.util.List;
import java.util.Locale;

public class ChartViews {
    public static class LineChart extends View {
        private final List<Float> values;
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        public LineChart(Context ctx, List<Float> values) {
            super(ctx);
            this.values = values;
            setLayerType(View.LAYER_TYPE_SOFTWARE, null);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            int w = getWidth();
            int h = getHeight();
            if (w <= 0 || h <= 0) return;
            float left = Ui.dp(getContext(), 42);
            float right = Ui.dp(getContext(), 8);
            float top = Ui.dp(getContext(), 8);
            float bottom = Ui.dp(getContext(), 16);
            float plotW = w - left - right;
            float plotH = h - top - bottom;
            if (plotW <= 0 || plotH <= 0) return;

            float min = Float.MAX_VALUE, max = -Float.MAX_VALUE;
            for (Float v : values) {
                if (v == null) continue;
                min = Math.min(min, v);
                max = Math.max(max, v);
            }
            if (values.isEmpty()) {
                min = 0; max = 1;
            }
            if (Math.abs(max - min) < 1e-6f) {
                max += 1;
                min -= 1;
            }
            float pad = (max - min) * 0.08f;
            min -= pad;
            max += pad;

            textPaint.setColor(Ui.DIM);
            textPaint.setTextSize(Ui.dp(getContext(), 9));
            p.setStrokeWidth(1f);
            p.setColor(Ui.LINE2);
            for (int i = 0; i <= 2; i++) {
                float y = top + plotH * i / 2f;
                canvas.drawLine(left, y, w - right, y, p);
            }
            textPaint.setTextAlign(Paint.Align.RIGHT);
            canvas.drawText(String.format(Locale.US, "%.1f", max), left - 4, top + Ui.dp(getContext(), 3), textPaint);
            canvas.drawText(String.format(Locale.US, "%.1f", min), left - 4, h - bottom, textPaint);

            if (values.size() < 2) {
                textPaint.setTextAlign(Paint.Align.CENTER);
                textPaint.setColor(Ui.MUTED);
                canvas.drawText("暂无足够曲线数据", w / 2f, h / 2f, textPaint);
                return;
            }

            Path line = new Path();
            Path fill = new Path();
            int n = values.size();
            for (int i = 0; i < n; i++) {
                float v = values.get(i) == null ? 0f : values.get(i);
                float x = left + plotW * i / (n - 1f);
                float y = top + plotH * (1f - (v - min) / (max - min));
                if (i == 0) {
                    line.moveTo(x, y);
                    fill.moveTo(x, top + plotH);
                    fill.lineTo(x, y);
                } else {
                    line.lineTo(x, y);
                    fill.lineTo(x, y);
                }
                if (i == n - 1) fill.lineTo(x, top + plotH);
            }
            fill.close();
            p.setStyle(Paint.Style.FILL);
            p.setColor(0x263fb950);
            canvas.drawPath(fill, p);
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(Ui.dp(getContext(), 2));
            p.setColor(Ui.GREEN);
            canvas.drawPath(line, p);
        }
    }

    public static class BarChart extends View {
        private final List<Float> values;
        private final List<String> labels;
        private final boolean showValues;
        private final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

        public BarChart(Context ctx, List<Float> values, List<String> labels) {
            this(ctx, values, labels, false);
        }

        public BarChart(Context ctx, List<Float> values, List<String> labels, boolean showValues) {
            super(ctx);
            this.values = values;
            this.labels = labels;
            this.showValues = showValues;
            setLayerType(View.LAYER_TYPE_SOFTWARE, null);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            int w = getWidth();
            int h = getHeight();
            if (w <= 0 || h <= 0) return;
            if (values.isEmpty()) {
                textPaint.setColor(Ui.MUTED);
                textPaint.setTextSize(Ui.dp(getContext(), 11));
                textPaint.setTextAlign(Paint.Align.CENTER);
                canvas.drawText("暂无图表数据", w / 2f, h / 2f, textPaint);
                return;
            }
            float left = Ui.dp(getContext(), 8);
            float right = Ui.dp(getContext(), 8);
            float top = Ui.dp(getContext(), showValues ? 18 : 8);
            float bottom = Ui.dp(getContext(), 18);
            float plotW = w - left - right;
            float plotH = h - top - bottom;
            float maxPos = 0f, maxNeg = 0f;
            for (Float v : values) {
                float f = v == null ? 0f : v;
                if (f > maxPos) maxPos = f;
                if (-f > maxNeg) maxNeg = -f;
            }
            float total = maxPos + maxNeg;
            if (total <= 1e-6f) total = 1f;
            float zeroY = top + plotH * (maxPos / total);
            p.setColor(Ui.LINE2);
            p.setStrokeWidth(1f);
            canvas.drawLine(left, zeroY, w - right, zeroY, p);
            int n = values.size();
            float slot = plotW / Math.max(1, n);
            float barW = Math.max(2f, slot * 0.62f);
            for (int i = 0; i < n; i++) {
                float v = values.get(i) == null ? 0f : values.get(i);
                float x = left + slot * i + (slot - barW) / 2f;
                float bh = plotH * Math.abs(v) / total;
                p.setColor(v >= 0 ? Ui.GREEN : Ui.RED);
                float topY = v >= 0 ? zeroY - bh : zeroY;
                float bottomY = v >= 0 ? zeroY : zeroY + bh;
                canvas.drawRect(x, topY, x + barW, bottomY, p);
                if (showValues && n <= 12) {
                    textPaint.setColor(v >= 0 ? Ui.GREEN : Ui.RED);
                    textPaint.setTextSize(Ui.dp(getContext(), 8));
                    textPaint.setTextAlign(Paint.Align.CENTER);
                    String valTxt = String.format(Locale.US, "%+.1f", v);
                    float tx = left + slot * i + slot / 2f;
                    float ty = v >= 0 ? topY - Ui.dp(getContext(), 3) : bottomY + Ui.dp(getContext(), 9);
                    if (ty < Ui.dp(getContext(), 9)) ty = topY + Ui.dp(getContext(), 10);
                    if (ty > h - Ui.dp(getContext(), 15)) ty = bottomY - Ui.dp(getContext(), 2);
                    canvas.drawText(valTxt, tx, ty, textPaint);
                }
            }
            textPaint.setColor(Ui.DIM);
            textPaint.setTextSize(Ui.dp(getContext(), 8));
            textPaint.setTextAlign(Paint.Align.CENTER);
            int step = Math.max(1, n / 6);
            for (int i = 0; i < n; i += step) {
                String lb = labels != null && i < labels.size() ? labels.get(i) : "";
                if (lb.matches("\\d{4}-\\d{2}-\\d{2}")) lb = lb.substring(5);
                else if (lb.length() > 5) lb = lb.substring(0, 5);
                float x = left + slot * i + slot / 2f;
                canvas.drawText(lb, x, h - Ui.dp(getContext(), 5), textPaint);
            }
        }
    }
}
