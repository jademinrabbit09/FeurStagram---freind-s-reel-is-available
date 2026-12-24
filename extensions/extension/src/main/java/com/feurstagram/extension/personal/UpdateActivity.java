package com.feurstagram.extension.personal;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Private destination of the immutable notification tap. No external URL is accepted. */
public final class UpdateActivity extends Activity {
    private TextView status;
    private Button action;
    private boolean waitingForSettings;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(48, 48, 48, 48);
        status = new TextView(this);
        status.setTextSize(18);
        status.setGravity(Gravity.CENTER);
        root.addView(status);
        action = new Button(this);
        root.addView(action);
        setContentView(root);
        if (saved == null) proceed();
        else message("업데이트를 다시 확인해 주세요.");
    }

    private void proceed() {
        if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
            status.setText("개인 업데이트 설치를 위해 Android 설정에서 FeurStagram의 앱 설치를 허용해 주세요.");
            action.setText("설정 열기");
            action.setOnClickListener(v -> {
                try {
                    waitingForSettings = true;
                    startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + getPackageName())));
                } catch (RuntimeException failure) {
                    waitingForSettings = false;
                    message("설정을 열 수 없습니다.");
                }
            });
            return;
        }
        status.setText("FeurStagram 개인 업데이트를 확인하고 있습니다.");
        action.setText("닫기");
        action.setOnClickListener(v -> finish());
        PersonalUpdateChecker.onTap(this, getIntent().getLongExtra("code", -1), getIntent().getStringExtra("hash"));
    }

    @Override protected void onResume() {
        super.onResume();
        if (waitingForSettings) {
            waitingForSettings = false;
            proceed();
        }
    }

    void message(String text) {
        status.setText(text);
        action.setText("닫기");
        action.setOnClickListener(v -> finish());
    }
}
