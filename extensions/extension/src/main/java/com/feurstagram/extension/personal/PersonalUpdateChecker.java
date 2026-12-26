package com.feurstagram.extension.personal;

import android.app.Dialog;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import com.feurstagram.extension.Config;
import com.feurstagram.extension.ProfileSettingsButton;
import com.feurstagram.extension.Settings;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

/** Personal releases only. All installation paths require consent and the same trust policy. */
public final class PersonalUpdateChecker {
    private static final String API = "https://api.github.com/repos/" + UpdatePolicy.REPOSITORY + "/releases/";
    private static final Handler UI = new Handler(Looper.getMainLooper());
    private static final AtomicBoolean CHECKED = new AtomicBoolean();
    private static final AtomicBoolean NOTES_CHECKED = new AtomicBoolean();
    private static final AtomicBoolean CHECKING = new AtomicBoolean();
    private static final AtomicBoolean INSTALLING = new AtomicBoolean();
    private static final int JSON_LIMIT = 1048576;
    private static volatile boolean updatePending;

    private PersonalUpdateChecker() {}

    public static boolean isUpdatePending() { return updatePending; }

    private static void setUpdatePending(boolean pending) {
        updatePending = pending;
        ProfileSettingsButton.refreshBadges();
    }

    /** Register the periodic check once per launch, even when an old job needs cancellation. */
    public static void check(Context context) {
        if (context != null && CHECKED.compareAndSet(false, true)) configure(context);
    }

    public static void configure(Context context) {
        Context app = context.getApplicationContext();
        if (app == null) return;
        new Thread(() -> {
            try { UpdateJob.schedule(app); } catch (RuntimeException ignored) { /* launch check still works */ }
            if (Config.isAutoUpdateEnabled()) backgroundCheck(app, () -> true);
            else {
                setUpdatePending(false);
                UpdateJob.clear(app);
            }
        }, "feur-schedule").start();
    }

    interface Active { boolean get(); }

    static void backgroundCheck(Context app, Active active) {
        if (!CHECKING.compareAndSet(false, true)) return;
        try {
            Offer offer = loadOffer(API + "latest");
            if (!active.get() || !Config.isAutoUpdateEnabled()) return;
            Map<String, Object> current = installed(app);
            boolean newer = offer != null && UpdatePolicy.isNewer(offer.candidate, current);
            setUpdatePending(newer);
            if (newer) UpdateJob.notifyOnce(app, offer.candidate, (long) current.get("versionCode"));
            else {
                String hints = readJson("https://api.github.com/repos/" + UpdatePolicy.REPOSITORY
                        + "/git/matching-refs/tags/phone-ready-", JSON_LIMIT, false, true);
                JSONArray refs = hints == null ? new JSONArray() : new JSONArray(hints);
                long code = -1;
                for (int i = 0; i < refs.length(); i++) {
                    JSONObject item = refs.getJSONObject(i);
                    if ("commit".equals(item.getJSONObject("object").optString("type")))
                        code = Math.max(code, UpdatePolicy.phoneCode(item.optString("ref")));
                }
                if (!active.get() || !Config.isAutoUpdateEnabled()) return;
                long installedCode = (long) current.get("versionCode");
                if (code > installedCode) UpdateJob.notifyTest(app, code, installedCode);
                else UpdateJob.clear(app);
            }
        } catch (Exception ignored) {
            // No official fallback, no permission prompts. Retry at the next scheduled check.
        } finally { CHECKING.set(false); }
    }

    static void onTap(UpdateActivity activity, long code, String digest) {
        new Thread(() -> {
            try {
                Offer offer = loadOffer(API + "latest");
                if (offer == null || !Config.isAutoUpdateEnabled() || offer.candidate.versionCode != code
                        || !offer.candidate.sha256.equals(digest) || !UpdatePolicy.isNewer(offer.candidate, installed(activity))) {
                    throw new IOException("Offer changed");
                }
                UI.post(() -> {
                    if (activity.isFinishing() || activity.isDestroyed()) return;
                    activity.message("다운로드 후 Android 설치 확인 창에서 승인해 주세요.");
                    beginDownload(activity, offer.candidate);
                });
            } catch (Exception failure) {
                UI.post(() -> activity.message("이 알림의 버전을 확인할 수 없습니다. 설정에서 업데이트를 다시 확인해 주세요."));
            }
        }, "feur-tap").start();
    }

    /** Settings and the debug bridge both enter the exact same personal path. */
    public static void checkNow(Context context) {
        if (context == null) return;
        toast(context, "Checking personal releases…");
        if (!CHECKING.compareAndSet(false, true)) {
            toast(context, "A personal update check is already running");
            return;
        }
        new Thread(() -> {
            try {
                Offer offer = loadOffer(API + "latest");
                if (offer == null) {
                    setUpdatePending(false);
                    toast(context, "No published personal update yet");
                    return;
                }
                if (UpdatePolicy.isNewer(offer.candidate, installed(context))) {
                    setUpdatePending(true);
                    UI.post(() -> approve(context, offer));
                } else {
                    setUpdatePending(false);
                    toast(context, "The installed personal build is up to date");
                }
            } catch (Exception rejected) {
                toast(context, "Personal update unavailable: " + reason(rejected));
            } finally {
                CHECKING.set(false);
            }
        }, "feur-personal-check").start();
    }

    /** Notes never cause a download and follow the automatic-check preference. */
    public static void checkWhatsNew(Context context) {
        if (context == null || !NOTES_CHECKED.compareAndSet(false, true)) return;
        try {
            PackageInfo info = currentPackage(context);
            String identity = "personal:" + versionCode(info);
            String seen = Config.getLastSeenVersion();
            if (seen == null || !Config.isAutoUpdateEnabled()) {
                Config.setLastSeenVersion(identity);
                return;
            }
            if (seen.equals(identity)) return;
            Bundle meta = info.applicationInfo == null ? null : info.applicationInfo.metaData;
            Object rawTag = meta == null ? null : meta.get("feur.personal.upstreamTag");
            if (!(rawTag instanceof String) || !((String) rawTag).matches("[A-Za-z0-9][A-Za-z0-9._-]{0,127}")) {
                Config.setLastSeenVersion(identity);
                return;
            }
            String tag = "personal-" + rawTag + "-r" + versionCode(info);
            new Thread(() -> {
                try {
                    Offer offer = loadOffer(API + "tags/" + tag);
                    if (offer != null && offer.candidate.versionCode == versionCode(info)) {
                        UI.post(() -> showNotes(context, offer));
                    }
                    Config.setLastSeenVersion(identity);
                } catch (Exception ignored) {
                    // Keep the unseen marker so a later launch may retry. There is no fallback.
                }
            }, "feur-personal-notes").start();
        } catch (Exception ignored) {
            // The previous clone has no build identity; do not invent an upstream tag.
        }
    }

    public static void showLatestNotes(Context context) {
        if (context == null) return;
        new Thread(() -> {
            try {
                Offer offer = loadOffer(API + "latest");
                if (offer == null) toast(context, "No published personal release notes yet");
                else UI.post(() -> showNotes(context, offer));
            } catch (Exception rejected) {
                toast(context, "Personal release notes unavailable: " + reason(rejected));
            }
        }, "feur-personal-latest-notes").start();
    }

    private static final class Offer {
        final UpdatePolicy.Candidate candidate;
        final String notes;
        Offer(UpdatePolicy.Candidate candidate, String notes) { this.candidate = candidate; this.notes = notes; }
    }

    private static Offer loadOffer(String apiUrl) throws Exception {
        String response = readJson(apiUrl, JSON_LIMIT, false, true);
        if (response == null) return null; // GitHub 404, including an empty repository.
        Map<String, Object> release = jsonObject(new JSONObject(response), 0);
        String manifestUrl = UpdatePolicy.manifestAssetUrl(release);
        String body = readJson(manifestUrl, (int) UpdatePolicy.MAX_MANIFEST_BYTES, true, false);
        UpdatePolicy.Candidate candidate = UpdatePolicy.validateRelease(jsonObject(new JSONObject(body), 0), release);
        Object notes = release.get("body");
        return new Offer(candidate, notes instanceof String ? (String) notes : "");
    }

    private static void showNotes(Context context, Offer offer) {
        Settings.showConfirm(context, "Personal release " + offer.candidate.versionName,
                offer.notes.isEmpty() ? "No release notes were provided." : offer.notes,
                "Close", Settings.PRIMARY, Settings.ON_PRIMARY, () -> {});
    }

    private static void approve(Context context, Offer offer) {
        String details = "Personal build " + offer.candidate.versionName + " (" + offer.candidate.versionCode + ")"
                + " is available from " + UpdatePolicy.REPOSITORY + ".\n\n"
                + "Download and verify this build, then open Android’s install confirmation?"
                + (offer.notes.isEmpty() ? "" : "\n\n" + offer.notes);
        Settings.showConfirm(context, "Personal update available", details, "Download and install",
                Settings.PRIMARY, Settings.ON_PRIMARY, () -> {
                    if (Build.VERSION.SDK_INT >= 26 && !context.getPackageManager().canRequestPackageInstalls()) {
                        Settings.showConfirm(context, "Allow personal updates",
                                "Enable installation for FeurStagram in Android settings, then check again.",
                                "Open settings", Settings.PRIMARY, Settings.ON_PRIMARY, () -> {
                                    try {
                                        Intent permission = new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                                Uri.parse("package:" + context.getPackageName()));
                                        context.startActivity(permission.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                                    } catch (Exception failure) { toast(context, "Unable to open Android installation settings"); }
                                });
                        return;
                    }
                    beginDownload(context, offer.candidate);
                });
    }

    private static void beginDownload(Context context, UpdatePolicy.Candidate candidate) {
        if (!INSTALLING.compareAndSet(false, true)) { toast(context, "A personal update is already in progress"); return; }
        Context app = context.getApplicationContext();
        if (app == null) app = context;
        final Context downloadContext = app;
        final DownloadUi progress;
        try { progress = new DownloadUi(context); }
        catch (Exception failure) { INSTALLING.set(false); toast(context, "Unable to open personal update progress"); return; }
        new Thread(() -> {
            File ownDownload = null;
            boolean committed = false;
            try {
                // Check identity again after consent and before creating the download.
                if (!UpdatePolicy.isNewer(candidate, installed(downloadContext))) throw new IOException("Build is no longer newer");
                ownDownload = File.createTempFile("feur-personal-update-", ".apk", downloadContext.getCacheDir());
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                long size = 0;
                HttpURLConnection connection = open(candidate.apkUrl, true);
                try (InputStream input = connection.getInputStream(); OutputStream output = new FileOutputStream(ownDownload)) {
                    byte[] buffer = new byte[131072];
                    int read;
                    while ((read = input.read(buffer)) != -1) {
                        progress.checkCancelled();
                        size += read;
                        if (size > candidate.size) throw new IOException("Download exceeds verified size");
                        output.write(buffer, 0, read);
                        digest.update(buffer, 0, read);
                        progress.update(size, candidate.size);
                    }
                } finally { connection.disconnect(); }
                progress.checkCancelled();
                Map<String, Object> archive = archive(downloadContext, ownDownload);
                UpdatePolicy.validateDownload(candidate, installed(downloadContext), archive, hex(digest.digest()), size);
                progress.status("Verified. Preparing Android’s install confirmation…");
                committed = stage(downloadContext, ownDownload, candidate, archive, progress);
            } catch (Cancelled cancelled) {
                toast(downloadContext, "Personal update cancelled");
            } catch (Exception rejected) {
                toast(downloadContext, "Personal update stopped: " + reason(rejected));
            } finally {
                // Only this task's uniquely created cache file is ever removed.
                if (ownDownload != null) ownDownload.delete();
                if (!committed) INSTALLING.set(false);
                UI.post(() -> {
                    progress.finish();
                    if (context instanceof UpdateActivity) ((UpdateActivity)context).finish();
                });
            }
        }, "feur-personal-download").start();
    }

    private static boolean stage(Context app, File apk, UpdatePolicy.Candidate candidate,
                                 Map<String, Object> archive, DownloadUi progress) throws Exception {
        PackageInstaller installer = app.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(UpdatePolicy.PACKAGE_NAME);
        params.setSize(candidate.size);
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED);
        int sessionId = installer.createSession(params);
        InstallStatus receiver = null;
        boolean committed = false;
        try (PackageInstaller.Session session = installer.openSession(sessionId)) {
            MessageDigest stagedDigest = MessageDigest.getInstance("SHA-256");
            long size = 0;
            try (InputStream input = new FileInputStream(apk); OutputStream output = session.openWrite("personal.apk", 0, candidate.size)) {
                byte[] buffer = new byte[131072];
                int read;
                while ((read = input.read(buffer)) != -1) {
                    progress.checkCancelled();
                    size += read;
                    if (size > candidate.size) throw new IOException("Staged APK exceeds verified size");
                    output.write(buffer, 0, read);
                    stagedDigest.update(buffer, 0, read);
                }
                session.fsync(output);
            }
            // Recheck staged bytes and current installed identity; the session now owns immutable bytes.
            UpdatePolicy.validateDownload(candidate, installed(app), archive, hex(stagedDigest.digest()), size);
            progress.checkCancelled();
            String action = "com.feurstagram.extension.personal.INSTALL." + UUID.randomUUID();
            receiver = new InstallStatus(app, installer, sessionId);
            IntentFilter filter = new IntentFilter(action);
            if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
            else app.registerReceiver(receiver, filter);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
            PendingIntent callback = PendingIntent.getBroadcast(app, sessionId,
                    new Intent(action).setPackage(app.getPackageName()), flags);
            session.commit(callback.getIntentSender());
            committed = true;
            return true;
        } finally {
            if (!committed) {
                if (receiver != null) receiver.unregister();
                try { installer.abandonSession(sessionId); } catch (Exception ignored) {}
            }
        }
    }

    private static final class InstallStatus extends BroadcastReceiver {
        private final Context app;
        private final PackageInstaller installer;
        private final int sessionId;
        private boolean prompted;
        InstallStatus(Context app, PackageInstaller installer, int sessionId) {
            this.app = app; this.installer = installer; this.sessionId = sessionId;
        }
        @Override public void onReceive(Context context, Intent intent) {
            if (intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1) != sessionId) return;
            int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, Integer.MIN_VALUE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                if (prompted) return;
                Intent confirmation = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                if (confirmation == null) { fail(); return; }
                try { context.startActivity(confirmation.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); prompted = true; }
                catch (Exception failure) { fail(); }
                return;
            }
            if (status < PackageInstaller.STATUS_SUCCESS || status > PackageInstaller.STATUS_FAILURE_TIMEOUT) return;
            unregister();
            INSTALLING.set(false);
            if (status != PackageInstaller.STATUS_SUCCESS) {
                toast(app, status == PackageInstaller.STATUS_FAILURE_ABORTED ? "Personal update cancelled" : "Android did not install the personal update");
            }
        }
        private void fail() {
            try { installer.abandonSession(sessionId); } catch (Exception ignored) {}
            unregister(); INSTALLING.set(false); toast(app, "Unable to open Android’s install confirmation");
        }
        void unregister() { try { app.unregisterReceiver(this); } catch (Exception ignored) {} }
    }

    private static final class Cancelled extends IOException {}

    private static final class DownloadUi {
        private final Dialog dialog;
        private final TextView status;
        private final ProgressBar bar;
        private final AtomicBoolean cancelled = new AtomicBoolean();
        private long lastPercent = -1;
        DownloadUi(Context context) {
            dialog = new Dialog(context);
            FrameLayout frame = Settings.cardFrame(context);
            LinearLayout card = Settings.addCard(context, frame);
            status = new TextView(context); Settings.body(status); status.setText("Downloading verified personal build…"); card.addView(status);
            bar = new ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal); bar.setMax(100); card.addView(bar);
            Button cancel = Settings.makeButton(context, "Cancel", Settings.PRIMARY, Settings.ON_PRIMARY, true);
            cancel.setOnClickListener(view -> { cancelled.set(true); dialog.dismiss(); }); card.addView(cancel);
            dialog.setOnCancelListener(ignored -> cancelled.set(true));
            dialog.setContentView(frame); Settings.styleWindow(dialog, 0, 0.6f); dialog.show();
        }
        void checkCancelled() throws Cancelled { if (cancelled.get()) throw new Cancelled(); }
        void update(long size, long total) {
            long percent = size * 100 / total;
            if (percent == lastPercent) return;
            lastPercent = percent;
            UI.post(() -> { bar.setProgress((int) percent); status.setText("Downloading personal build… " + percent + "%"); });
        }
        void status(String message) { UI.post(() -> status.setText(message)); }
        void finish() {
            dialog.setOnCancelListener(null);
            if (dialog.isShowing()) dialog.dismiss();
        }
    }

    private static PackageInfo currentPackage(Context context) throws PackageManager.NameNotFoundException {
        return context.getPackageManager().getPackageInfo(context.getPackageName(), packageFlags());
    }
    private static Map<String, Object> installed(Context context) throws Exception { return snapshot(currentPackage(context)); }
    private static Map<String, Object> archive(Context context, File apk) throws Exception {
        PackageInfo info = context.getPackageManager().getPackageArchiveInfo(apk.getAbsolutePath(), packageFlags());
        if (info == null) throw new IOException("Android could not parse the APK");
        return snapshot(info);
    }
    private static int packageFlags() {
        return PackageManager.GET_META_DATA | (Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES);
    }
    private static long versionCode(PackageInfo info) { return Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode; }
    private static Map<String, Object> snapshot(PackageInfo info) throws Exception {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("package", info.packageName); result.put("versionCode", versionCode(info)); result.put("versionName", info.versionName);
        Signature[] signatures = Build.VERSION.SDK_INT >= 28
                ? (info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners()) : info.signatures;
        List<String> signers = new ArrayList<>();
        if (signatures != null) for (Signature signature : signatures) {
            signers.add(hex(MessageDigest.getInstance("SHA-256").digest(signature.toByteArray())));
        }
        result.put("signers", signers);
        Map<String, Object> metadata = new LinkedHashMap<>();
        Bundle bundle = info.applicationInfo == null ? null : info.applicationInfo.metaData;
        if (bundle != null) for (String key : bundle.keySet()) metadata.put(key, bundle.get(key));
        result.put("metadata", metadata);
        return result;
    }

    private static String readJson(String url, int limit, boolean asset, boolean missingAllowed) throws Exception {
        HttpURLConnection connection = null;
        try {
            try { connection = open(url, asset); }
            catch (MissingRelease missing) { if (missingAllowed) return null; throw missing; }
            try (InputStream input = connection.getInputStream(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192]; int read;
                while ((read = input.read(buffer)) != -1) {
                    if ((long) bytes.size() + read > limit) throw new IOException("Release JSON exceeds size limit");
                    bytes.write(buffer, 0, read);
                }
                return bytes.toString(StandardCharsets.UTF_8.name());
            }
        } finally { if (connection != null) connection.disconnect(); }
    }
    private static final class MissingRelease extends IOException {}
    private static HttpURLConnection open(String requestedUrl, boolean asset) throws Exception {
        URL url = new URL(requestedUrl);
        for (int redirects = 0; redirects <= 3; redirects++) {
            HttpURLConnection connection = (HttpURLConnection) url.openConnection();
            connection.setInstanceFollowRedirects(false); connection.setConnectTimeout(15000); connection.setReadTimeout(30000);
            connection.setRequestProperty("User-Agent", "FeurStagram-PersonalUpdater");
            connection.setRequestProperty("Accept", asset ? "application/octet-stream" : "application/vnd.github+json");
            int code;
            try { code = connection.getResponseCode(); } catch (Exception failure) { connection.disconnect(); throw failure; }
            if (code == HttpURLConnection.HTTP_OK) return connection;
            String location = connection.getHeaderField("Location"); connection.disconnect();
            if (code == HttpURLConnection.HTTP_NOT_FOUND) throw new MissingRelease();
            if (!asset || (code != 301 && code != 302 && code != 303 && code != 307 && code != 308) || location == null) {
                throw new IOException("GitHub request failed (" + code + ")");
            }
            URL target = new URL(url, location);
            // GitHub moves release bytes to its own signed asset storage. No other host is a fallback.
            UpdatePolicy.validateAssetRedirect(target.toExternalForm());
            url = target;
        }
        throw new IOException("Too many GitHub asset redirects");
    }

    private static Map<String, Object> jsonObject(JSONObject object, int depth) throws Exception {
        if (depth > 32) throw new IOException("Release JSON is too deeply nested");
        Map<String, Object> result = new LinkedHashMap<>();
        Iterator<String> keys = object.keys();
        while (keys.hasNext()) { String key = keys.next(); result.put(key, jsonValue(object.get(key), depth + 1)); }
        return result;
    }
    private static Object jsonValue(Object value, int depth) throws Exception {
        if (depth > 32) throw new IOException("Release JSON is too deeply nested");
        if (value instanceof JSONObject) return jsonObject((JSONObject) value, depth);
        if (value instanceof JSONArray) {
            JSONArray array = (JSONArray) value; List<Object> result = new ArrayList<>();
            for (int i = 0; i < array.length(); i++) result.add(jsonValue(array.get(i), depth + 1));
            return result;
        }
        return value == JSONObject.NULL ? null : value;
    }
    private static String hex(byte[] bytes) {
        char[] digits = "0123456789abcdef".toCharArray(); char[] hex = new char[bytes.length * 2];
        for (int i = 0; i < bytes.length; i++) { int value = bytes[i] & 255; hex[i * 2] = digits[value >>> 4]; hex[i * 2 + 1] = digits[value & 15]; }
        return new String(hex);
    }
    private static String reason(Exception failure) {
        String message = failure.getMessage();
        return failure instanceof IllegalArgumentException && message != null ? message : "verification or network request failed";
    }
    private static void toast(Context context, String message) { UI.post(() -> Toast.makeText(context, message, Toast.LENGTH_LONG).show()); }
}
