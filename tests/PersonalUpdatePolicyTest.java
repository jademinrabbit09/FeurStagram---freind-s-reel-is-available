import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Runs the production trust policy directly, without Android or network mocks. */
public final class PersonalUpdatePolicyTest {
    private static final String REPO = "jademinrabbit09/FeurStagram---freind-s-reel-is-available";
    private static final String PACKAGE = "com.instagram.android.feurstagram";
    private static final String CERT = "301f3f08b064fc151841e701bfc49c5b2855cefe69b71143c0b8e1d6fc269e54";
    private static final String HASH = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private static final String SOURCE = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private static final String UPSTREAM = "cccccccccccccccccccccccccccccccccccccccc";
    private static final String TAG = "personal-v451-0-0-20-80-r385611396";
    private static final String BASE = "https://github.com/" + REPO + "/releases/download/" + TAG + "/";
    private static final List<String> FEATURES = Arrays.asList("dm-single-reel", "dm-return", "reels-tab-block",
            "explore-block", "stories-notes-account-access", "upstream-ad-block");
    private static Class<?> policy;
    private static int tests;

    public static void main(String[] args) throws Exception {
        test("Private phone draft hints cannot select an arbitrary URL or version", () -> {
            if (!("https://github.com/" + REPO + "/releases").equals(com.feurstagram.extension.personal.UpdatePolicy.PHONE_TEST_PAGE))
                throw new AssertionError("Test notifications must open the fork's signed-in release list");
            if (com.feurstagram.extension.personal.UpdatePolicy.phoneCode("refs/tags/phone-ready-386421782") != 386421782L)
                throw new AssertionError("Ready hint missed");
            for (String hint : new String[]{"refs/tags/phone-test-386421782", "refs/tags/phone-ready-0",
                    "refs/tags/phone-ready-2147483647", "refs/tags/phone-ready-001", "refs/tags/phone-ready-12/evil",
                    "https://github.com/other/releases", null})
                if (com.feurstagram.extension.personal.UpdatePolicy.phoneCode(hint) != -1)
                    throw new AssertionError("Unsafe hint");
        });
        test("Notification deduplication and rollback", () -> {
            var p = com.feurstagram.extension.personal.UpdatePolicy.class;
            var alert = p.getMethod("shouldNotify",long.class,long.class,long.class);
            if (!(boolean)alert.invoke(null, 200L,199L,0L)
                    || (boolean)alert.invoke(null,200L,199L,200L)
                    || (boolean)alert.invoke(null,199L,200L,0L)
                    || (boolean)alert.invoke(null,200L,199L,201L)) throw new AssertionError("Duplicate/old alert");
        });
        try {
            policy = Class.forName("com.feurstagram.extension.personal.UpdatePolicy");
        } catch (ClassNotFoundException missing) {
            throw new AssertionError("Personal release trust policy must exist before any update can be accepted", missing);
        }
        test("accepts a verified personal release and archive", () -> {
            Object candidate = release(manifest(), github());
            if (!newer(candidate, installed())) throw new AssertionError("Higher versionCode must be offered");
            download(candidate, installed(), archive(), HASH, 12345L);
        });
        test("same installed versionCode is not offered", () -> {
            Map<String, Object> installed = installed(); installed.put("versionCode", 385611396L);
            if (newer(release(manifest(), github()), installed)) throw new AssertionError("Equal version offered");
        });
        test("lower versionCode is not offered", () -> {
            Map<String, Object> installed = installed(); installed.put("versionCode", 385611397L);
            if (newer(release(manifest(), github()), installed)) throw new AssertionError("Downgrade offered");
        });
        test("installed floor cannot be bypassed", () -> {
            Map<String, Object> m = manifest(); child(m, "apk").put("versionCode", 385611395L);
            m.put("tag", "personal-v451-0-0-20-80-r385611395");
            Map<String, Object> g = githubFor("personal-v451-0-0-20-80-r385611395");
            Map<String, Object> current = installed(); current.put("versionCode", 1L);
            if (newer(release(m, g), current)) throw new AssertionError("Floor bypassed");
        });
        rejectedManifest("upstream repository", "repository", "jean-voila/FeurStagram");
        rejectedManifest("unrelated repository", "repository", "attacker/FeurStagram");
        rejectedManifest("future schema", "schema", 2L);
        rejectedManifest("coerced schema", "schema", "1");
        rejectedManifest("beta channel", "channel", "beta");
        rejectedManifest("unpinned manifest certificate", "signerSha256", HASH);
        rejectedManifest("unsupported patch version", "customPatchVersion", "1.0.0");
        rejectedManifest("malformed patch version", "customPatchVersion", "newest");
        rejectedManifest("prerelease patch version", "customPatchVersion", "3.0.0-beta");
        test("future stable personal patch versions can update the existing updater", () -> {
            Map<String, Object> m = manifest(); m.put("customPatchVersion", "3.0.0");
            Map<String, Object> a = archive(); child(a, "metadata").put("feur.personal.patchVersion", "3.0.0");
            Object candidate = release(m, github());
            if (!newer(candidate, installed())) throw new AssertionError("Future patch version update blocked");
            download(candidate, installed(), a, HASH, 12345L);
        });
        test("future upstream version is accepted with a higher clone versionCode", () -> {
            Map<String, Object> m = manifest(); child(m, "upstream").put("tag", "v452-0-0-1-2");
            m.put("tag", "personal-v452-0-0-1-2-r385611396");
            child(m, "apk").put("versionName", "452.0.0.1.2");
            Map<String, Object> a = archive(); a.put("versionName", "452.0.0.1.2");
            child(a, "metadata").put("feur.personal.upstreamTag", "v452-0-0-1-2");
            download(release(m, githubFor("personal-v452-0-0-1-2-r385611396")), installed(), a, HASH, 12345L);
        });
        rejectedManifest("malformed source SHA", "sourceCommit", "bbbb");
        rejectedManifest("uppercase source SHA", "sourceCommit", SOURCE.toUpperCase());
        rejectedManifest("mismatched tag version", "tag", "personal-v451-0-0-20-80-r385611397");
        rejectedManifest("unsafe tag", "tag", "../../main");
        rejectedApk("wrong package", "package", "com.instagram.android");
        rejectedApk("wrong filename", "name", "feurstagram-clone.apk");
        rejectedApk("invalid hash", "sha256", "bad");
        rejectedApk("uppercase hash", "sha256", HASH.toUpperCase());
        rejectedApk("empty file", "size", 0L);
        rejectedApk("negative file size", "size", -1L);
        rejectedApk("fractional versionCode", "versionCode", 385611396.5);
        rejectedApk("coerced versionCode", "versionCode", "385611396");
        rejectedApk("zero versionCode", "versionCode", 0L);
        rejectedApk("empty versionName", "versionName", "");
        test("missing feature is rejected", () -> {
            Map<String, Object> m = manifest(); m.put("features", Arrays.asList("dm-single-reel"));
            rejected(() -> release(m, github()));
        });
        test("duplicate feature is rejected", () -> {
            Map<String, Object> m = manifest(); List<String> f = new ArrayList<>(FEATURES); f.add("dm-return");
            m.put("features", f); rejected(() -> release(m, github()));
        });
        for (String check : Arrays.asList("sourceCi", "patches", "dex", "device")) {
            test("failed " + check + " gate is rejected", () -> {
                Map<String, Object> m = manifest(); child(m, "checks").put(check, false);
                rejected(() -> release(m, github()));
            });
            test("coerced " + check + " gate is rejected", () -> {
                Map<String, Object> m = manifest(); child(m, "checks").put(check, "true");
                rejected(() -> release(m, github()));
            });
        }
        test("wrong upstream lineage is rejected", () -> {
            Map<String, Object> m = manifest(); child(m, "upstream").put("repository", "attacker/repo");
            rejected(() -> release(m, github()));
        });
        test("malformed upstream commit is rejected", () -> {
            Map<String, Object> m = manifest(); child(m, "upstream").put("commit", "cccc");
            rejected(() -> release(m, github()));
        });
        for (String field : Arrays.asList("draft", "prerelease")) {
            test(field + " release is rejected", () -> {
                Map<String, Object> g = github(); g.put(field, true); rejected(() -> release(manifest(), g));
            });
        }
        test("substituted release tag is rejected", () -> {
            Map<String, Object> g = github(); g.put("tag_name", "different"); rejected(() -> release(manifest(), g));
        });
        test("external release page is rejected", () -> {
            Map<String, Object> g = github(); g.put("html_url", "https://example.com/release");
            rejected(() -> release(manifest(), g));
        });
        for (int i = 0; i < 2; i++) {
            final int at = i;
            for (String url : Arrays.asList("https://github.com/jean-voila/FeurStagram/releases/download/" + TAG + "/x.apk",
                    "https://example.com/x.apk", BASE.replace("https:", "http:") + "feurstagram-personal-clone.apk",
                    BASE + "feurstagram-personal-clone.apk?download=1", BASE + "../feurstagram-personal-clone.apk")) {
                test("substituted asset URL " + i + " " + url, () -> {
                    Map<String, Object> g = github(); assets(g).get(at).put("browser_download_url", url);
                    rejected(() -> release(manifest(), g));
                });
            }
        }
        test("duplicate manifest asset is rejected", () -> {
            Map<String, Object> g = github(); assets(g).add(new LinkedHashMap<>(assets(g).get(0)));
            rejected(() -> release(manifest(), g));
        });
        test("missing APK asset is rejected", () -> {
            Map<String, Object> g = github(); assets(g).remove(1); rejected(() -> release(manifest(), g));
        });
        test("GitHub APK size substitution is rejected", () -> {
            Map<String, Object> g = github(); assets(g).get(1).put("size", 12346L);
            rejected(() -> release(manifest(), g));
        });
        rejectedInstalled("wrong installed package", "package", "com.instagram.android");
        rejectedInstalled("wrong installed signer", "signers", Arrays.asList(HASH));
        rejectedInstalled("multiple installed signers", "signers", Arrays.asList(CERT, CERT));
        rejectedInstalled("missing installed signer", "signers", new ArrayList<String>());
        test("download hash substitution is rejected", () -> rejected(() -> download(release(manifest(), github()), installed(), archive(), CERT, 12345L)));
        test("truncated download is rejected", () -> rejected(() -> download(release(manifest(), github()), installed(), archive(), HASH, 12344L)));
        rejectedArchive("wrong archive package", "package", "com.instagram.android");
        rejectedArchive("wrong archive versionCode", "versionCode", 385611397L);
        rejectedArchive("wrong archive versionName", "versionName", "450.0.0.0.0");
        rejectedArchive("wrong archive signer", "signers", Arrays.asList(HASH));
        rejectedArchive("multiple archive signers", "signers", Arrays.asList(CERT, CERT));
        rejectedArchive("missing archive signer", "signers", new ArrayList<String>());
        for (String key : Arrays.asList("repository", "patchVersion", "sourceCommit", "upstreamTag", "upstreamCommit", "features")) {
            test("substituted archive metadata " + key + " is rejected", () -> {
                Map<String, Object> a = archive(); child(a, "metadata").put("feur.personal." + key, "wrong");
                rejected(() -> download(release(manifest(), github()), installed(), a, HASH, 12345L));
            });
            test("missing archive metadata " + key + " is rejected", () -> {
                Map<String, Object> a = archive(); child(a, "metadata").remove("feur.personal." + key);
                rejected(() -> download(release(manifest(), github()), installed(), a, HASH, 12345L));
            });
        }
        test("version changing after approval is rechecked before staging", () -> {
            Map<String, Object> current = installed(); current.put("versionCode", 385611396L);
            rejected(() -> download(release(manifest(), github()), current, archive(), HASH, 12345L));
        });
        test("candidate snapshots are immutable against wire-map mutation", () -> {
            Map<String, Object> m = manifest(); Object candidate = release(m, github());
            child(m, "apk").put("sha256", CERT); m.put("sourceCommit", UPSTREAM);
            download(candidate, installed(), archive(), HASH, 12345L);
        });
        test("GitHub signed release storage redirects are allowed", () -> {
            redirect("https://release-assets.githubusercontent.com/github-production-release-asset/1/2?sig=abc");
            redirect("https://objects.githubusercontent.com/github-production-release-asset-123/abc?sig=abc");
        });
        for (String target : Arrays.asList("https://example.com/update.apk", "http://release-assets.githubusercontent.com/file",
                "https://release-assets.githubusercontent.com.evil.example/file", "https://user@release-assets.githubusercontent.com/file",
                "https://release-assets.githubusercontent.com:444/file", "https://release-assets.githubusercontent.com/file#fragment",
                "https://github.com/jean-voila/FeurStagram/releases/latest")) {
            test("unsafe redirect is rejected " + target, () -> rejected(() -> redirect(target)));
        }
        System.out.println("PASS: " + tests + " personal update policy tests");
    }

    private static void rejectedManifest(String name, String key, Object value) throws Exception {
        test(name, () -> { Map<String, Object> m = manifest(); m.put(key, value); rejected(() -> release(m, github())); });
    }
    private static void rejectedApk(String name, String key, Object value) throws Exception {
        test(name, () -> { Map<String, Object> m = manifest(); child(m, "apk").put(key, value); rejected(() -> release(m, github())); });
    }
    private static void rejectedInstalled(String name, String key, Object value) throws Exception {
        test(name, () -> { Map<String, Object> i = installed(); i.put(key, value); rejected(() -> newer(release(manifest(), github()), i)); });
    }
    private static void rejectedArchive(String name, String key, Object value) throws Exception {
        test(name, () -> { Map<String, Object> a = archive(); a.put(key, value); rejected(() -> download(release(manifest(), github()), installed(), a, HASH, 12345L)); });
    }
    private static Object release(Map<String, Object> m, Map<String, Object> g) throws Exception {
        return invoke("validateRelease", new Class<?>[]{Map.class, Map.class}, m, g);
    }
    private static boolean newer(Object candidate, Map<String, Object> current) throws Exception {
        return (Boolean) invoke("isNewer", new Class<?>[]{candidate.getClass(), Map.class}, candidate, current);
    }
    private static void download(Object candidate, Map<String, Object> current, Map<String, Object> archive, String sha, long size) throws Exception {
        invoke("validateDownload", new Class<?>[]{candidate.getClass(), Map.class, Map.class, String.class, long.class}, candidate, current, archive, sha, size);
    }
    private static Object invoke(String name, Class<?>[] types, Object... args) throws Exception {
        Method method = policy.getMethod(name, types);
        try { return method.invoke(null, args); }
        catch (InvocationTargetException error) {
            Throwable cause = error.getCause();
            if (cause instanceof RuntimeException) throw (RuntimeException) cause;
            if (cause instanceof Error) throw (Error) cause;
            throw error;
        }
    }
    private static void redirect(String target) throws Exception {
        invoke("validateAssetRedirect", new Class<?>[]{String.class}, target);
    }
    private interface Checked { void run() throws Exception; }
    private static void test(String name, Checked body) throws Exception {
        try { body.run(); tests++; }
        catch (Throwable error) { throw new AssertionError(name, error); }
    }
    private static void rejected(Checked body) throws Exception {
        try { body.run(); } catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("Untrusted input was accepted");
    }
    private static Map<String, Object> manifest() {
        return map("schema", 1L, "repository", REPO, "tag", TAG, "channel", "stable",
                "apk", map("name", "feurstagram-personal-clone.apk", "sha256", HASH, "size", 12345L,
                        "package", PACKAGE, "versionCode", 385611396L, "versionName", "451.0.0.20.80"),
                "signerSha256", CERT, "customPatchVersion", "2.0.0",
                "upstream", map("repository", "jean-voila/FeurStagram", "tag", "v451-0-0-20-80", "commit", UPSTREAM),
                "sourceCommit", SOURCE, "features", new ArrayList<>(FEATURES),
                "checks", map("sourceCi", true, "patches", true, "dex", true, "device", true));
    }
    private static Map<String, Object> github() { return githubFor(TAG); }
    private static Map<String, Object> githubFor(String tag) {
        String base = "https://github.com/" + REPO + "/releases/download/" + tag + "/";
        List<Map<String, Object>> assets = new ArrayList<>();
        assets.add(map("name", "personal-release.json", "size", 2048L, "browser_download_url", base + "personal-release.json"));
        assets.add(map("name", "feurstagram-personal-clone.apk", "size", 12345L, "browser_download_url", base + "feurstagram-personal-clone.apk"));
        return map("tag_name", tag, "html_url", "https://github.com/" + REPO + "/releases/tag/" + tag,
                "draft", false, "prerelease", false, "assets", assets);
    }
    private static Map<String, Object> installed() {
        return map("package", PACKAGE, "versionCode", 385611395L, "signers", Arrays.asList(CERT));
    }
    private static Map<String, Object> archive() {
        Map<String, Object> a = installed(); a.put("versionCode", 385611396L); a.put("versionName", "451.0.0.20.80");
        a.put("metadata", map("feur.personal.repository", REPO, "feur.personal.patchVersion", "2.0.0",
                "feur.personal.sourceCommit", SOURCE, "feur.personal.upstreamTag", "v451-0-0-20-80",
                "feur.personal.upstreamCommit", UPSTREAM, "feur.personal.features", String.join(",", FEATURES)));
        return a;
    }
    private static Map<String, Object> map(Object... pairs) {
        Map<String, Object> map = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) map.put((String) pairs[i], pairs[i + 1]);
        return map;
    }
    @SuppressWarnings("unchecked")
    private static Map<String, Object> child(Map<String, Object> map, String key) { return (Map<String, Object>) map.get(key); }
    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> assets(Map<String, Object> map) { return (List<Map<String, Object>>) map.get("assets"); }
}
