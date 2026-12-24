package com.feurstagram.extension.personal;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import com.feurstagram.extension.Config;

/** The periodic job only checks metadata. It never opens an activity or downloads an APK. */
public final class UpdateJob extends JobService {
    private static final int ID = 0x46455552;
    private static final String CHANNEL = "feur.personal.updates";
    private static final long PERIOD = 6L * 60 * 60 * 1000;
    private volatile JobParameters running;

    static void schedule(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        ComponentName component = new ComponentName(context, UpdateJob.class);
        if (jobs == null) return;
        for (JobInfo job : jobs.getAllPendingJobs()) {
            if (job.getId() != ID) continue;
            if (!component.equals(job.getService())) return;
            if (!Config.isAutoUpdateEnabled()) jobs.cancel(ID);
            return;
        }
        if (Config.isAutoUpdateEnabled()) {
            jobs.schedule(new JobInfo.Builder(ID, component)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setPeriodic(PERIOD).setPersisted(true).build());
        }
    }

    @Override public boolean onStartJob(JobParameters params) {
        if (!Config.isAutoUpdateEnabled()) return false;
        running = params;
        new Thread(() -> {
            try {
                PersonalUpdateChecker.backgroundCheck(getApplicationContext(), () -> running == params);
            } finally {
                new android.os.Handler(getMainLooper()).post(() -> {
                    if (running == params) {
                        running = null;
                        jobFinished(params, false);
                    }
                });
            }
        }, "feur-check-job").start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) {
        if (running == params) running = null;
        return false;
    }

    static void clear(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager != null) manager.cancel(CHANNEL, ID);
    }

    static void notifyOnce(Context context, UpdatePolicy.Candidate candidate, long installed) {
        SharedPreferences prefs = context.getSharedPreferences(CHANNEL, MODE_PRIVATE);
        if (!Config.isAutoUpdateEnabled() ||
                !UpdatePolicy.shouldNotify(candidate.versionCode, installed, prefs.getLong("notified", 0))) return;
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager == null || (Build.VERSION.SDK_INT >= 24 && !manager.areNotificationsEnabled())) return;
        if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != 0) return;
        Notification.Builder builder;
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(new NotificationChannel(CHANNEL, "FeurStagram 개인 업데이트",
                    NotificationManager.IMPORTANCE_DEFAULT));
            if (manager.getNotificationChannel(CHANNEL).getImportance() == NotificationManager.IMPORTANCE_NONE) return;
            builder = new Notification.Builder(context, CHANNEL);
        } else builder = new Notification.Builder(context);
        Intent intent = new Intent(context, UpdateActivity.class)
                .setAction(CHANNEL + "." + candidate.versionCode)
                .putExtra("code", candidate.versionCode).putExtra("hash", candidate.sha256);
        PendingIntent tap = PendingIntent.getActivity(context, ID, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        manager.notify(CHANNEL, ID, builder.setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle("FeurStagram 업데이트 가능")
                .setContentText(candidate.versionName + " · 눌러서 다운로드")
                .setContentIntent(tap).setAutoCancel(true).setOnlyAlertOnce(true).build());
        prefs.edit().putLong("notified", candidate.versionCode).apply();
    }
}
