package com.feurstagram.extension.personal;

import java.net.URI;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Pure Java trust boundary. No network, Android, debug overrides or installation side effects. */
public final class UpdatePolicy {
    // Pinned from custom/config.json. Source/build gates must keep these in sync.
    public static final String REPOSITORY = "jademinrabbit09/FeurStagram---freind-s-reel-is-available";
    public static final String PHONE_TEST_PAGE = "https://github.com/" + REPOSITORY + "/releases";
    public static final String UPSTREAM_REPOSITORY = "jean-voila/FeurStagram";
    public static final String PACKAGE_NAME = "com.instagram.android.feurstagram";
    public static final String SIGNER_SHA256 = "301f3f08b064fc151841e701bfc49c5b2855cefe69b71143c0b8e1d6fc269e54";
    /** Compatibility floor, not an exact match: future personal patches must remain updateable. */
    public static final String PATCH_VERSION = "2.0.0";
    public static final long INSTALLED_VERSION_CODE_FLOOR = 385611395L;
    public static final String MANIFEST_ASSET = "personal-release.json";
    public static final String APK_ASSET = "feurstagram-personal-clone.apk";
    public static final long MAX_MANIFEST_BYTES = 131072L;
    public static final long MAX_APK_BYTES = 2147483647L;
    public static final Set<String> REQUIRED_FEATURES = Collections.unmodifiableSet(new LinkedHashSet<>(Arrays.asList(
            "dm-single-reel", "dm-return", "reels-tab-block", "explore-block",
            "stories-notes-account-access", "upstream-ad-block")));

    private UpdatePolicy() {}

    /** A ready tag can only announce a private phone test. It never authorizes installation. */
    public static long phoneCode(String ref) {
        String prefix = "refs/tags/phone-ready-";
        if (ref == null || !ref.startsWith(prefix)) return -1;
        String value = ref.substring(prefix.length());
        if (!value.matches("[1-9][0-9]{0,9}")) return -1;
        long code = Long.parseLong(value);
        return code <= 2100000000L ? code : -1;
    }

    public static boolean shouldNotify(long offered, long installed, long notified) {
        return offered > installed && offered > notified;
    }

    /** Immutable snapshot of validated manifest and GitHub asset facts. */
    public static final class Candidate {
        public final String tag, manifestUrl, apkUrl, sha256, versionName;
        public final String sourceCommit, upstreamTag, upstreamCommit, patchVersion;
        public final long versionCode, size;
        public final Set<String> features;

        private Candidate(String tag, String sha256, String versionName, long versionCode, long size,
                          String sourceCommit, String upstreamTag, String upstreamCommit,
                          String patchVersion, Set<String> features) {
            this.tag = tag;
            this.manifestUrl = assetUrl(tag, MANIFEST_ASSET);
            this.apkUrl = assetUrl(tag, APK_ASSET);
            this.sha256 = sha256;
            this.versionName = versionName;
            this.versionCode = versionCode;
            this.size = size;
            this.sourceCommit = sourceCommit;
            this.upstreamTag = upstreamTag;
            this.upstreamCommit = upstreamCommit;
            this.patchVersion = patchVersion;
            this.features = Collections.unmodifiableSet(new LinkedHashSet<>(features));
        }
    }

    /** Validate the release before any manifest bytes are requested. */
    public static String manifestAssetUrl(Map<String, ?> release) {
        String tag = releaseTag(release);
        asset(release, tag, MANIFEST_ASSET, MAX_MANIFEST_BYTES);
        asset(release, tag, APK_ASSET, MAX_APK_BYTES);
        return assetUrl(tag, MANIFEST_ASSET);
    }

    /** GitHub's authenticated release endpoint may deliver bytes through its own asset storage. */
    public static void validateAssetRedirect(String target) {
        require(target != null, "Missing asset redirect");
        URI uri = URI.create(target);
        String host = uri.getHost();
        require("https".equals(uri.getScheme()) && uri.getUserInfo() == null && uri.getFragment() == null
                && (uri.getPort() == -1 || uri.getPort() == 443)
                && ("release-assets.githubusercontent.com".equals(host) || "objects.githubusercontent.com".equals(host)),
                "Untrusted asset redirect");
    }

    /** Reject unsafe/missing/coerced fields, then snapshot the offer. */
    public static Candidate validateRelease(Map<String, ?> manifest, Map<String, ?> release) {
        equal(integer(manifest, "schema"), 1L, "Unsupported manifest schema");
        equal(string(manifest, "repository"), REPOSITORY, "Wrong personal repository");
        equal(string(manifest, "channel"), "stable", "Only stable releases are supported");
        equal(string(manifest, "signerSha256"), SIGNER_SHA256, "Wrong pinned signer");
        String patchVersion = string(manifest, "customPatchVersion");
        require(supportsPatchVersion(patchVersion), "Unsupported personal patch version");
        String sourceCommit = sha40(string(manifest, "sourceCommit"));
        Map<String, ?> upstream = object(manifest, "upstream");
        equal(string(upstream, "repository"), UPSTREAM_REPOSITORY, "Wrong upstream lineage");
        String upstreamTag = string(upstream, "tag");
        require(upstreamTag.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,127}"), "Unsafe upstream tag");
        String upstreamCommit = sha40(string(upstream, "commit"));
        Set<String> features = features(list(manifest, "features"));
        require(features.containsAll(REQUIRED_FEATURES), "Required personal features are missing");
        Map<String, ?> checks = object(manifest, "checks");
        for (String key : Arrays.asList("sourceCi", "patches", "dex", "device")) {
            require(Boolean.TRUE.equals(value(checks, key)), "Required verification failed: " + key);
        }
        Map<String, ?> apk = object(manifest, "apk");
        equal(string(apk, "name"), APK_ASSET, "Wrong APK asset name");
        equal(string(apk, "package"), PACKAGE_NAME, "Wrong clone package");
        String hash = string(apk, "sha256");
        require(hash.matches("[0-9a-f]{64}"), "Invalid APK SHA256");
        long size = bounded(integer(apk, "size"), MAX_APK_BYTES, "Invalid APK size");
        long code = bounded(integer(apk, "versionCode"), Integer.MAX_VALUE, "Invalid APK versionCode");
        String name = string(apk, "versionName");
        require(name.length() <= 128 && name.trim().equals(name), "Invalid versionName");
        String tag = string(manifest, "tag");
        equal(tag, "personal-" + upstreamTag + "-r" + code, "Manifest tag does not identify this APK");
        equal(releaseTag(release), tag, "Release/manifest tag mismatch");
        asset(release, tag, MANIFEST_ASSET, MAX_MANIFEST_BYTES);
        equal(asset(release, tag, APK_ASSET, MAX_APK_BYTES), size, "GitHub/manifest APK size mismatch");
        return new Candidate(tag, hash, name, code, size, sourceCommit, upstreamTag, upstreamCommit, patchVersion, features);
    }

    /** A valid release is offered only above both the installed code and the known baseline. */
    public static boolean isNewer(Candidate candidate, Map<String, ?> installed) {
        require(candidate != null, "Missing candidate");
        long code = trustedPackage(installed);
        return candidate.versionCode > Math.max(code, INSTALLED_VERSION_CODE_FLOOR);
    }

    /** Final boundary, rerun with current installed facts immediately before staging. */
    public static void validateDownload(Candidate candidate, Map<String, ?> installed, Map<String, ?> archive,
                                        String actualSha256, long actualSize) {
        require(isNewer(candidate, installed), "Update must have a strictly higher versionCode");
        equal(actualSha256, candidate.sha256, "Downloaded APK hash mismatch");
        equal(actualSize, candidate.size, "Downloaded APK size mismatch");
        equal(trustedPackage(archive), candidate.versionCode, "Archive versionCode mismatch");
        equal(string(archive, "versionName"), candidate.versionName, "Archive versionName mismatch");
        Map<String, ?> metadata = object(archive, "metadata");
        equal(string(metadata, "feur.personal.repository"), REPOSITORY, "Archive repository mismatch");
        equal(string(metadata, "feur.personal.patchVersion"), candidate.patchVersion, "Archive patch version mismatch");
        equal(string(metadata, "feur.personal.sourceCommit"), candidate.sourceCommit, "Archive source commit mismatch");
        equal(string(metadata, "feur.personal.upstreamTag"), candidate.upstreamTag, "Archive upstream tag mismatch");
        equal(string(metadata, "feur.personal.upstreamCommit"), candidate.upstreamCommit, "Archive upstream commit mismatch");
        String csv = string(metadata, "feur.personal.features");
        equal(features(Arrays.asList(csv.split(",", -1))), candidate.features, "Archive feature identity mismatch");
    }

    private static long trustedPackage(Map<String, ?> snapshot) {
        equal(string(snapshot, "package"), PACKAGE_NAME, "Wrong installed/archive package");
        List<?> signers = list(snapshot, "signers");
        require(signers.size() == 1, "Exactly one installed/archive signer is required");
        equal(signers.get(0), SIGNER_SHA256, "Installed/archive signer is not pinned");
        return bounded(integer(snapshot, "versionCode"), Integer.MAX_VALUE, "Invalid installed/archive versionCode");
    }

    private static String releaseTag(Map<String, ?> release) {
        require(Boolean.FALSE.equals(value(release, "draft")), "Draft release rejected");
        require(Boolean.FALSE.equals(value(release, "prerelease")), "Prerelease rejected");
        String tag = string(release, "tag_name");
        require(tag.matches("personal-[A-Za-z0-9][A-Za-z0-9._-]{0,127}-r[1-9][0-9]{0,9}"), "Unsafe personal release tag");
        equal(string(release, "html_url"), "https://github.com/" + REPOSITORY + "/releases/tag/" + tag, "Wrong release page");
        return tag;
    }

    private static String assetUrl(String tag, String name) {
        return "https://github.com/" + REPOSITORY + "/releases/download/" + tag + "/" + name;
    }

    private static long asset(Map<String, ?> release, String tag, String name, long maximum) {
        Map<String, ?> found = null;
        for (Object entry : list(release, "assets")) {
            require(entry instanceof Map, "Malformed release asset");
            @SuppressWarnings("unchecked") Map<String, ?> row = (Map<String, ?>) entry;
            if (!name.equals(value(row, "name"))) continue;
            require(found == null, "Duplicate release asset: " + name);
            found = row;
        }
        require(found != null, "Missing release asset: " + name);
        equal(string(found, "browser_download_url"), assetUrl(tag, name), "Wrong asset URL: " + name);
        return bounded(integer(found, "size"), maximum, "Invalid asset size: " + name);
    }

    private static Set<String> features(List<?> values) {
        Set<String> result = new LinkedHashSet<>();
        require(!values.isEmpty() && values.size() <= 64, "Invalid features");
        for (Object value : values) {
            require(value instanceof String && ((String) value).matches("[a-z][a-z0-9-]{0,63}"), "Invalid feature name");
            require(result.add((String) value), "Duplicate feature");
        }
        return result;
    }

    private static String sha40(String value) {
        require(value.matches("[0-9a-f]{40}"), "Invalid source/upstream commit SHA");
        return value;
    }

    private static boolean supportsPatchVersion(String version) {
        if (!version.matches("(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})")) return false;
        String[] candidate = version.split("\\.");
        String[] minimum = PATCH_VERSION.split("\\.");
        for (int i = 0; i < 3; i++) {
            int comparison = Integer.compare(Integer.parseInt(candidate[i]), Integer.parseInt(minimum[i]));
            if (comparison != 0) return comparison > 0;
        }
        return true;
    }

    private static Object value(Map<String, ?> map, String key) {
        require(map != null && map.containsKey(key), "Missing field: " + key);
        Object value = map.get(key);
        require(value != null, "Null field: " + key);
        return value;
    }

    private static String string(Map<String, ?> map, String key) {
        Object value = value(map, key);
        require(value instanceof String && !((String) value).isEmpty(), "Expected nonempty string: " + key);
        return (String) value;
    }

    private static long integer(Map<String, ?> map, String key) {
        Object value = value(map, key);
        require(value instanceof Byte || value instanceof Short || value instanceof Integer || value instanceof Long,
                "Expected integer: " + key);
        return ((Number) value).longValue();
    }

    @SuppressWarnings("unchecked")
    private static Map<String, ?> object(Map<String, ?> map, String key) {
        Object value = value(map, key);
        require(value instanceof Map, "Expected object: " + key);
        return (Map<String, ?>) value;
    }

    private static List<?> list(Map<String, ?> map, String key) {
        Object value = value(map, key);
        require(value instanceof List, "Expected array: " + key);
        return (List<?>) value;
    }

    private static long bounded(long value, long maximum, String message) {
        require(value > 0 && value <= maximum, message);
        return value;
    }

    private static void equal(Object actual, Object expected, String message) {
        require(expected != null && expected.equals(actual), message);
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new IllegalArgumentException(message);
    }
}
