package kr.stelltimes.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.ProgressBar;
import android.widget.TextView;

/**
 * 스텔 타임즈 — 안드로이드 웹뷰 래퍼(패키지 kr.stelltimes.app).
 *
 * GitHub Pages 에 올라간 서버리스 모바일 웹앱(https://bbongae0813-bit.github.io/stell-times-app/app/)을
 * 주소창 없는 앱 창으로 연다. 앱 안의 카드·제목을 누르면 외부 링크(치지직·유튜브·X·스텔라이브 등)는
 * 시스템 브라우저나 해당 앱(치지직/유튜브 앱)으로 넘기고, 인터넷이 없으면 다시 시도 화면을 보여 준다.
 *
 * v1.2.1: Android WebView 에는 웹 Notification API 가 없어서, 순수 Android SDK 만으로 네이티브 알림
 * 브리지(window.StellTimesNative)를 심는다. 웹 화면은 이 브리지로 시스템 알림을 띄우고(진동 포함),
 * 알림을 누르면 MainActivity 가 열리며 알림에 담긴 주소(있으면)를 연다.
 */
public class MainActivity extends Activity {

    private static final String APP_URL = "https://bbongae0813-bit.github.io/stell-times-app/app/";
    private static final String APP_HOST = "bbongae0813-bit.github.io";
    private static final String APP_PATH_PREFIX = "/stell-times-app/app/";
    /** 웹 화면의 isStandalone() 이 네이티브 앱 안임을 알아채도록 UA 끝에 붙인다. */
    private static final String NATIVE_UA_TAG = " StellTimesAndroid/1.2.1";
    private static final int REQ_NOTIFICATIONS = 1001;

    /** 웹에서 부르는 네이티브 브리지 이름(window.StellTimesNative) */
    private static final String BRIDGE_NAME = "StellTimesNative";
    /** 알림 채널 id(Android 8+ 필수) */
    private static final String CHANNEL_ID = "stell_times_alerts";
    /** 알림 클릭 시 열 주소를 MainActivity 에 넘기는 Intent extra */
    private static final String EXTRA_NOTIF_URL = "stell_notif_url";
    private static final int NOTIF_ID_BASE = 2000;
    private static final long[] VIBRATE_PATTERN = new long[]{120, 60, 120};

    private WebView webView;
    private ProgressBar progress;
    private View errorView;
    private TextView errorText;
    private boolean hasError = false;
    private StellTimesBridge bridge;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webView);
        progress = findViewById(R.id.progress);
        errorView = findViewById(R.id.errorView);
        errorText = findViewById(R.id.errorText);
        Button retry = findViewById(R.id.retryButton);

        createNotificationChannel();

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setLoadsImagesAutomatically(true);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + NATIVE_UA_TAG);
        webView.setBackgroundColor(0xFF09090F);

        // 웹의 알림 발송·권한 처리를 네이티브로 연결한다(우리 앱 화면에서만 노출 — onPageStarted 에서 재확인).
        bridge = new StellTimesBridge();
        webView.addJavascriptInterface(bridge, BRIDGE_NAME);

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                progress.setProgress(newProgress);
                progress.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
            }
        });

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleUrl(request.getUrl().toString());
            }

            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return handleUrl(url);
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                progress.setVisibility(View.VISIBLE);
                syncNativeBridge(url);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progress.setVisibility(View.GONE);
                if (!hasError) errorView.setVisibility(View.GONE);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) showError();
            }
        });

        retry.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                hasError = false;
                errorView.setVisibility(View.GONE);
                progress.setVisibility(View.VISIBLE);
                if (webView.getUrl() == null || webView.getUrl().startsWith("about:")) webView.loadUrl(APP_URL);
                else webView.reload();
            }
        });

        if (savedInstanceState != null && webView.restoreState(savedInstanceState) != null) {
            // 화면 회전 등으로 다시 만들어졌을 때 이전 화면 그대로 복원
        } else {
            webView.loadUrl(APP_URL);
        }

        // 알림을 눌러서 앱이 새로 열렸으면 알림에 담긴 주소를 연다.
        handleNotificationIntent(getIntent());

        // 안드로이드 13(API 33)+ 에서는 알림 권한을 물어야 한다(거부해도 앱은 그대로 동작).
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
        }
    }

    /** Android 8(API 26)+ 알림 채널 — stell_times_alerts(진동 켜짐, 중요도 HIGH). */
    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        NotificationChannel ch = new NotificationChannel(
                CHANNEL_ID,
                getString(R.string.notif_channel_name),
                NotificationManager.IMPORTANCE_HIGH);
        ch.setDescription(getString(R.string.notif_channel_desc));
        ch.enableVibration(true);
        ch.setVibrationPattern(VIBRATE_PATTERN);
        ch.setShowBadge(true);
        nm.createNotificationChannel(ch);
    }

    /** 네이티브 알림 브리지는 우리 앱 화면(/stell-times-app/app/)에만 노출한다. */
    private void syncNativeBridge(String url) {
        try {
            Uri uri = Uri.parse(url == null ? "" : url);
            String host = uri.getHost();
            String path = uri.getPath() == null ? "/" : uri.getPath();
            boolean ours = host != null && APP_HOST.equalsIgnoreCase(host) && path.startsWith(APP_PATH_PREFIX);
            if (ours) {
                if (bridge == null) bridge = new StellTimesBridge();
                webView.addJavascriptInterface(bridge, BRIDGE_NAME);
            } else {
                webView.removeJavascriptInterface(BRIDGE_NAME);
            }
        } catch (Exception ignored) {
        }
    }

    /**
     * 웹(모바일 화면)이 window.StellTimesNative 로 부르는 네이티브 알림 브리지.
     * 외부 라이브러리 없이 Android SDK 만 쓴다.
     */
    private class StellTimesBridge {

        @JavascriptInterface
        public boolean isAvailable() {
            return true;
        }

        @JavascriptInterface
        public boolean hasPermission() {
            // Android 13 미만은 알림에 런타임 권한이 없다.
            if (Build.VERSION.SDK_INT < 33) return true;
            return checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
        }

        @JavascriptInterface
        public void requestPermission() {
            // JS 브리지 스레드에서 불리므로 UI 스레드로 옮겨 권한 창을 띄운다.
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    if (Build.VERSION.SDK_INT >= 33 && !hasPermission()) {
                        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
                    } else {
                        notifyWebPermResult();
                    }
                }
            });
        }

        @JavascriptInterface
        public boolean showNotification(String title, String body, String url, boolean vibrate) {
            if (Build.VERSION.SDK_INT >= 33 && !hasPermission()) {
                // 권한이 아직 없으면 알림을 띄우지 않는다(웹이 requestPermission() 을 이어서 부른다).
                return false;
            }
            return postNotification(title, body, url, vibrate);
        }
    }

    /** 알림을 실제로 띄운다. vibrate=true 이면 짧게 두 번 진동한다. */
    @SuppressWarnings("deprecation")
    private boolean postNotification(String title, String body, String url, boolean vibrate) {
        String t = title == null ? "" : title.trim();
        if (t.isEmpty()) t = getString(R.string.app_name);
        String b = body == null ? "" : body.trim();
        String link = url == null ? "" : url.trim();

        // 알림 클릭 → MainActivity 열기(이미 열려 있으면 onNewIntent 로 주소만 전달).
        Intent open = new Intent(this, MainActivity.class);
        open.setAction(Intent.ACTION_MAIN);
        open.addCategory(Intent.CATEGORY_LAUNCHER);
        open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (!link.isEmpty()) open.putExtra(EXTRA_NOTIF_URL, link);

        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 23) piFlags |= PendingIntent.FLAG_IMMUTABLE;
        PendingIntent pi = PendingIntent.getActivity(this, NOTIF_ID_BASE, open, piFlags);

        Notification.Builder nb;
        if (Build.VERSION.SDK_INT >= 26) {
            nb = new Notification.Builder(this, CHANNEL_ID);
        } else {
            nb = new Notification.Builder(this);
            if (vibrate) nb.setVibrate(VIBRATE_PATTERN);
        }
        nb.setSmallIcon(R.drawable.ic_stat_notify)
                .setContentTitle(t)
                .setContentText(b)
                .setStyle(new Notification.BigTextStyle().bigText(b))
                .setAutoCancel(true)
                .setContentIntent(pi)
                .setPriority(vibrate ? Notification.PRIORITY_HIGH : Notification.PRIORITY_DEFAULT);

        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return false;
        int id = NOTIF_ID_BASE + (int) (System.currentTimeMillis() % 100000);
        try {
            nm.notify(id, nb.build());
        } catch (SecurityException e) {
            return false;
        }
        if (vibrate) vibrateNow();
        return true;
    }

    /** vibrate=true 일 때 짧은 진동(120ms - 60ms - 120ms). */
    private void vibrateNow() {
        try {
            Vibrator v = null;
            if (Build.VERSION.SDK_INT >= 31) {
                VibratorManager vm = (VibratorManager) getSystemService(Context.VIBRATOR_MANAGER_SERVICE);
                if (vm != null) v = vm.getDefaultVibrator();
            } else {
                v = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
            }
            if (v == null || !v.hasVibrator()) return;
            if (Build.VERSION.SDK_INT >= 26) {
                v.vibrate(VibrationEffect.createWaveform(VIBRATE_PATTERN, -1));
            } else {
                v.vibrate(VIBRATE_PATTERN, -1);
            }
        } catch (Exception ignored) {
            // 진동은 실패해도 알림은 그대로 띄운다.
        }
    }

    /** 웹 화면에 권한 요청 결과를 알려 UI 를 다시 그리게 한다(대기 중인 테스트 알림도 이때 띄운다). */
    private void notifyWebPermResult() {
        if (webView == null) return;
        try {
            webView.evaluateJavascript("window.stellNativePermResult && window.stellNativePermResult()", null);
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIFICATIONS) notifyWebPermResult();
    }

    /** 알림을 눌러 열렸을 때: 알림에 담긴 주소가 있으면 연다(외부 링크는 ACTION_VIEW). */
    private void handleNotificationIntent(Intent intent) {
        if (intent == null) return;
        String url = intent.getStringExtra(EXTRA_NOTIF_URL);
        if (url == null || url.trim().isEmpty()) return;
        intent.removeExtra(EXTRA_NOTIF_URL);
        url = url.trim();
        Uri uri = Uri.parse(url);
        String scheme = uri.getScheme();
        if (scheme == null || !(scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https"))) return;
        String host = uri.getHost();
        if (host != null && APP_HOST.equalsIgnoreCase(host)) {
            String path = uri.getPath() == null ? "/" : uri.getPath();
            if (path.startsWith(APP_PATH_PREFIX)) {
                if (webView != null) webView.loadUrl(url);
                return;
            }
        }
        openExternal(uri);
    }

    /** true 를 돌려주면 웹뷰가 그 주소를 직접 열지 않고 우리가(외부 앱으로) 처리한다는 뜻. */
    private boolean handleUrl(String url) {
        if (url == null) return false;
        Uri uri = Uri.parse(url);
        String host = uri.getHost();
        if (host == null) return false;

        // 앱 자체(GitHub Pages 의 /stell-times-app/app/)와 데이터 JSON 은 웹뷰 안에서 연다.
        if (APP_HOST.equalsIgnoreCase(host)) {
            String path = uri.getPath() == null ? "/" : uri.getPath();
            if (path.startsWith(APP_PATH_PREFIX)) return false;
            openExternal(uri);   // 같은 사이트의 랜딩 페이지 등은 브라우저로
            return true;
        }
        // 치지직 · 유튜브 · X · 스텔라이브 · 팬딩 · 달위키 등 모든 외부 링크 → 시스템 브라우저/해당 앱
        openExternal(uri);
        return true;
    }

    private void openExternal(Uri uri) {
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, uri);
            i.addCategory(Intent.CATEGORY_BROWSABLE);
            startActivity(i);
        } catch (ActivityNotFoundException e) {
            // 열 수 있는 앱이 하나도 없으면 웹뷰에서 그대로 연다.
            webView.loadUrl(uri.toString());
        }
    }

    private void showError() {
        hasError = true;
        progress.setVisibility(View.GONE);
        errorText.setText(getString(R.string.offline_message));
        errorView.setVisibility(View.VISIBLE);
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) webView.saveState(outState);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        // 알림을 눌렀는데 앱이 이미 열려 있으면 여기로 들어온다.
        handleNotificationIntent(intent);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();   // 뒤로가기: 앱 안 히스토리를 먼저 따라간다
            return;
        }
        super.onBackPressed();
    }
}
