package com.myok.pacontrol;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

public class Ui {
    public static final int BG = Color.parseColor("#0d1117");
    public static final int CARD = Color.parseColor("#161b22");
    public static final int CARD2 = Color.parseColor("#1c2128");
    public static final int LINE = Color.parseColor("#30363d");
    public static final int LINE2 = Color.parseColor("#21262d");
    public static final int TEXT = Color.parseColor("#c9d1d9");
    public static final int MUTED = Color.parseColor("#8b949e");
    public static final int DIM = Color.parseColor("#6e7681");
    public static final int GREEN = Color.parseColor("#3fb950");
    public static final int RED = Color.parseColor("#f85149");
    public static final int BLUE = Color.parseColor("#1f6feb");
    public static final int BLUE_TEXT = Color.parseColor("#58a6ff");
    public static final int YELLOW = Color.parseColor("#d29922");
    public static final int DANGER_BG = Color.parseColor("#3d1518");

    public static int dp(Context ctx, float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, ctx.getResources().getDisplayMetrics()));
    }

    public static GradientDrawable bg(int color, float radiusDp, int strokeColor) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dpColor(radiusDp));
        if (strokeColor != 0) d.setStroke(1, strokeColor);
        return d;
    }

    private static float dpColor(float radiusDp) {
        return radiusDp * 3f;
    }

    public static LinearLayout v(Context ctx) {
        LinearLayout l = new LinearLayout(ctx);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }

    public static LinearLayout h(Context ctx) {
        LinearLayout l = new LinearLayout(ctx);
        l.setOrientation(LinearLayout.HORIZONTAL);
        l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }

    public static TextView text(Context ctx, String s, float sp, int color, boolean bold) {
        TextView tv = new TextView(ctx);
        tv.setText(s);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        tv.setTextColor(color);
        if (bold) tv.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return tv;
    }

    public static TextView title(Context ctx, String s) {
        TextView tv = text(ctx, s, 20, TEXT, true);
        tv.setPadding(0, dp(ctx, 4), 0, dp(ctx, 8));
        return tv;
    }

    public static TextView label(Context ctx, String s) {
        return text(ctx, s, 11, MUTED, false);
    }

    public static LinearLayout card(Context ctx) {
        LinearLayout c = v(ctx);
        c.setBackground(bg(CARD, 12, LINE));
        int p = dp(ctx, 12);
        c.setPadding(p, p, p, p);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(ctx, 8);
        c.setLayoutParams(lp);
        return c;
    }

    public static TextView section(Context ctx, String s) {
        TextView tv = text(ctx, s, 12, MUTED, true);
        tv.setPadding(0, 0, 0, dp(ctx, 6));
        return tv;
    }

    public static Button btn(Context ctx, String s, int style) {
        Button b = new Button(ctx);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        b.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        int bgColor = style == 1 ? BLUE : style == 2 ? DANGER_BG : CARD2;
        int txtColor = style == 1 ? Color.WHITE : style == 2 ? RED : TEXT;
        b.setBackground(bg(bgColor, 7, style == 0 ? LINE : 0));
        b.setTextColor(txtColor);
        b.setPadding(dp(ctx, 8), dp(ctx, 6), dp(ctx, 8), dp(ctx, 6));
        b.setMinHeight(dp(ctx, 34));
        b.setMinimumHeight(dp(ctx, 34));
        b.setElevation(0);
        return b;
    }

    public static EditText input(Context ctx, String hint, String value) {
        EditText e = new EditText(ctx);
        e.setHint(hint);
        e.setText(value == null ? "" : value);
        e.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        e.setTextColor(TEXT);
        e.setHintTextColor(DIM);
        e.setBackground(bg(BG, 7, LINE));
        int p = dp(ctx, 8);
        e.setPadding(p, dp(ctx, 6), p, dp(ctx, 6));
        e.setSingleLine(true);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(ctx, 6);
        e.setLayoutParams(lp);
        return e;
    }

    public static EditText numberInput(Context ctx, String hint, String value) {
        EditText e = input(ctx, hint, value);
        e.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        return e;
    }

    public static LinearLayout field(Context ctx, String label, String value, Integer valueColor) {
        LinearLayout box = v(ctx);
        box.setBackground(bg(BG, 8, LINE));
        int p = dp(ctx, 7);
        box.setPadding(p, p, p, p);
        box.addView(label(ctx, label));
        TextView tv = text(ctx, value, 13, (valueColor == null || valueColor == 0) ? TEXT : valueColor, true);
        tv.setPadding(0, dp(ctx, 2), 0, 0);
        box.addView(tv);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        lp.rightMargin = dp(ctx, 4);
        lp.bottomMargin = dp(ctx, 4);
        box.setLayoutParams(lp);
        return box;
    }

    public static LinearLayout fieldsRow(Context ctx, View... views) {
        LinearLayout row = h(ctx);
        for (View v : views) {
            if (v.getLayoutParams() == null) {
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
                lp.rightMargin = dp(ctx, 4);
                v.setLayoutParams(lp);
            }
            row.addView(v);
        }
        return row;
    }

    public static LinearLayout rowLine(Context ctx, String left, View right) {
        LinearLayout row = h(ctx);
        row.setPadding(0, dp(ctx, 4), 0, dp(ctx, 4));
        TextView tv = text(ctx, left, 12, TEXT, false);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        row.addView(tv, lp);
        if (right != null) row.addView(right);
        return row;
    }

    public static Switch switchView(Context ctx, String text, boolean checked) {
        Switch sw = new Switch(ctx);
        sw.setText(text);
        sw.setTextColor(TEXT);
        sw.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        sw.setChecked(checked);
        return sw;
    }

    public static Spinner spinner(Context ctx, List<String> items) {
        Spinner sp = new Spinner(ctx);
        ArrayAdapter<String> ad = new ArrayAdapter<>(ctx, android.R.layout.simple_spinner_item, new ArrayList<>(items));
        ad.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        sp.setAdapter(ad);
        sp.setBackground(bg(BG, 7, LINE));
        sp.setPadding(dp(ctx, 6), dp(ctx, 4), dp(ctx, 6), dp(ctx, 4));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(ctx, 6);
        sp.setLayoutParams(lp);
        return sp;
    }

    public static LinearLayout.LayoutParams matchParams(Context ctx, int bottomMarginDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(ctx, bottomMarginDp);
        return lp;
    }

    public static LinearLayout.LayoutParams weightParams(float weight, int bottomMarginDp) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, weight);
        return lp;
    }

    public static View spacer(Context ctx, int hDp) {
        View v = new View(ctx);
        v.setLayoutParams(new LinearLayout.LayoutParams(1, dp(ctx, hDp)));
        return v;
    }
}
