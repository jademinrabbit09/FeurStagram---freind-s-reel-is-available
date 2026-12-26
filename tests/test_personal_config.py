"""Run the actual Config source with a small in-memory Android preference stub."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT/'extensions/extension/src/main/java/com/feurstagram/extension/Config.java'


class PersonalDefaultsTest(unittest.TestCase):
    def test_surface_defaults_are_shared_by_legacy_ui_and_settings(self):
        stubs = {
            'Context.java': """package android.content;
public class Context {
    public static final int MODE_PRIVATE = 0;
    public static final SharedPreferences prefs = new SharedPreferences();
    public static String granted;
    public int checkSelfPermission(String key) { return key.equals(granted) ? 0 : -1; }
    public SharedPreferences getSharedPreferences(String name, int mode) { return prefs; }
}""",
            'ActivityThread.java': """package android.app;
public class ActivityThread {
    public static android.content.Context currentApplication() { return new android.content.Context(); }
}""",
            'SharedPreferences.java': """package android.content;
public class SharedPreferences {
    public static class Editor extends SharedPreferences {
        Editor(java.util.Map<String,Object> existing) { values = existing; }
    }
    protected java.util.Map<String,Object> values = new java.util.HashMap<>();
    public boolean contains(String key) { return values.containsKey(key); }
    public java.util.Map<String,Object> getAll() { return new java.util.HashMap<>(values); }
    public boolean getBoolean(String k, boolean d) { return (boolean) values.getOrDefault(k,d); }
    public long getLong(String k, long d) { return (long) values.getOrDefault(k,d); }
    public int getInt(String k, int d) { return (int) values.getOrDefault(k,d); }
    public String getString(String k, String d) { return (String) values.getOrDefault(k,d); }
    public Editor edit() { return new Editor(values); }
    public SharedPreferences putBoolean(String k, boolean v) { values.put(k,v); return this; }
    public SharedPreferences putLong(String k, long v) { values.put(k,v); return this; }
    public SharedPreferences putInt(String k, int v) { values.put(k,v); return this; }
    public SharedPreferences putString(String k, String v) { values.put(k,v); return this; }
    public SharedPreferences remove(String k) { values.remove(k); return this; }
    public void apply() {}
    public boolean commit() { return true; }
}""",
            'Timer.java': """package com.feurstagram.extension;
class Timer { static boolean unlocks(String key) { return false; } }""",
            'CheckDefaults.java': """package com.feurstagram.extension;
public class CheckDefaults {
    enum Step {
        CONTACT_INVITE, CONTACT_INVITE_NO_SKIP_BUTTON, CONTACT_INVITE_REDESIGN_C,
        CONTACT_INVITE_UPDATED_TEXT_NO_ILLUSTRATION, PARTIAL_CONTACT_IMPORT,
        QUICK_PERMISSIONS, SAC_QUICK_PERMISSIONS, PUSH_OPT_IN, ACCOUNT_PRIVACY,
        DISCOVER_PEOPLE, CONTACT_INVITE_SETTINGS, UNKNOWN
    }
    private static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    public static void main(String[] args) {
        if (args.length > 0) {
            android.content.SharedPreferences prefs = android.content.Context.prefs;
            prefs.edit().putBoolean("auto_update", false).apply();
            boolean explicit = args[0].equals("explicit");
            if (explicit) prefs.edit().putBoolean("block_reels", false).apply();
            check(Config.isReelsBlocked() == !explicit, "Changed existing Reel setting");
            check(!Config.isAutoUpdateEnabled(), "Changed existing update preference");
            return;
        }
        check(!Config.isNotesBlocked(), "Notes settings default");
        check(!Config.getBlocked("block_notes", true), "Legacy UI hides default-visible Notes");
        check(!Config.isStoriesBlocked() && !Config.isNotificationsButtonBlocked(), "Stories/notifications default");
        check(Config.isExploreBlocked() && Config.isReelsBlocked() && Config.isAdsBlocked(), "Content block default");
        check(Config.isNavTabShown("nav_show_search") && !Config.isReelsTabShown(), "Search / Reels navigation default");
        check(Config.isAutoUpdateEnabled(), "Check by default, never auto-install");
        Config.setBlocked("auto_update", false);
        check(!Config.isAutoUpdateEnabled(), "Existing opt-out must survive");
        check(Config.hidePermissionReminders(), "Permission reminders visible by default");
        check(Config.skipLocationPrimer(), "Extra primer when location is denied");
        for (String access : new String[]{"FINE", "COARSE"}) {
            android.content.Context.granted = "android.permission.ACCESS_" + access + "_LOCATION";
            check(!Config.skipLocationPrimer(), "Respect " + access + " location");
        }
        android.content.Context.granted = null;
        String ci = "com.bloks.www.bloks.ig.ndx.ci.entry.screen";
        String ls = "com.bloks.www.bloks.ig.ndx.ls.entry.screen";
        for (int resume = 0; resume < 3; resume++) {
            check(Config.hidePermissionScreen(ci, null), "Contacts reminder");
            check(Config.hidePermissionScreen("query", ls), "Location reminder");
        }
        for (String other : new String[]{null, "", "account_search", ci + ".settings",
                "com.bloks.www.bloks.ig.ndx.push.entry.screen", "direct", "camera", "location_device_permission"}) {
            check(!Config.hidePermissionScreen(other, other), "Unrelated screen " + other);
        }
        Config.setBlocked("hide_toasts", false);
        check(Config.hidePermissionScreen(ls, ci), "Independent of toast preference");
        java.util.List<Object> steps = new java.util.ArrayList<>();
        for (int launch = 0; launch < 3; launch++) {
            check(!Config.contactNuxEligible(true) && !Config.contactNuxEligible(false), "Contact eligibility");
            steps.clear();
            for (Step step : Step.values()) Config.addAutomaticStep(steps, step, step);
            check(steps.equals(java.util.Arrays.asList(Step.PUSH_OPT_IN, Step.ACCOUNT_PRIVACY,
                    Step.DISCOVER_PEOPLE, Step.CONTACT_INVITE_SETTINGS, Step.UNKNOWN)), "Wrong automatic steps: " + steps);
            steps.clear();
            check(!Config.addAutomaticStep(steps, "invite", Step.CONTACT_INVITE) && steps.isEmpty(),
                    "Contact-only response should use the empty list path");
        }
        android.content.Context.granted = "android.permission.READ_CONTACTS";
        check(Config.addAutomaticStep(steps, "other permissions", Step.QUICK_PERMISSIONS), "No contact request needed");
        check(!Config.addAutomaticStep(steps, "sync", Step.CONTACT_INVITE), "Sync reminders after permission grant");
        android.content.Context.granted = null;
        Config.setBlocked("hide_permission_reminders", false);
        check(Config.contactNuxEligible(true) && !Config.contactNuxEligible(false), "Restore original eligibility");
        steps.clear();
        for (Step step : Step.values()) check(Config.addAutomaticStep(steps, step, step), "Opt-out dropped a step");
        check(steps.equals(java.util.Arrays.asList(Step.values())), "Original order and count");
        check(!Config.skipLocationPrimer(), "Location opt-out");
        check(!Config.hidePermissionReminders() && !Config.hidePermissionScreen(ls, ci), "Manual opt-out");
        Config.setBlocked("block_notes", true);
        check(Config.isNotesBlocked() && Config.getBlocked("block_notes", false), "Explicit block must win");
        Config.setBlocked("block_notes", false);
        check(!Config.isNotesBlocked() && !Config.getBlocked("block_notes", true), "Explicit visibility must win");
    }
}""",
        }
        home = os.environ.get('JAVA_HOME')
        def java(name):
            return str(Path(home)/'bin'/(name+('.exe' if os.name=='nt' else ''))) if home else name
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            for name, text in stubs.items():
                (out/name).write_text(text, encoding='utf-8')
            subprocess.run([java('javac'), '-encoding', 'UTF-8', '-d', out, CONFIG,
                            *out.glob('*.java')], check=True)
            for scenario in ([], ['legacy'], ['explicit']):
                result = subprocess.run([java('java'), '-cp', out, 'com.feurstagram.extension.CheckDefaults', *scenario],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
