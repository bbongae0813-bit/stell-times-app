package kr.stelltimes.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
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
 */
public class MainActivity extends Activity {

    private static final String APP_URL = "https://bbongae0813-bit.github.io/stell-times-app/app/";
    private static final String APP_HOST = "bbongae0813-bit.github.io";
    private static final String APP_PATH_PREFIX = "/stell-times-app/app/";
    /** 웹 화면의 isStandalone() 이 네이티브 앱 안임을 알아채도록 UA 끝에 붙인다. */
    private static final String NATIVE_UA_TAG = " StellTimesAndroid/1.2.0";
    private static final int REQ_NOTIFICATIONS = 1001;

    private WebView webView;
    private ProgressBar progress;
    private View errorView;
    private TextView errorText;
    private boolean hasError = false;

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

        // 안드로이드 13(API 33)+ 에서는 알림 권한을 물어야 한다(거부해도 앱은 그대로 동작).
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIFICATIONS);
        }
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
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();   // 뒤로가기: 앱 안 히스토리를 먼저 따라간다
            return;
        }
        super.onBackPressed();
    }
}
