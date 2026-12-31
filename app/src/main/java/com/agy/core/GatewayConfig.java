package com.agy.core;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Non-secret settings for the language server's OpenAI Chat Completions gateway. */
public final class GatewayConfig {
    private static final String SESSION_HEADER = "x-opencode-session";

    public final String url;
    public final String models;
    public final Map<String, String> headers;

    public GatewayConfig(String baseUrl, String modelIds) {
        this(baseUrl, modelIds, "");
    }

    public GatewayConfig(String baseUrl, String modelIds, String customHeaders) {
        String base = baseUrl == null ? "" : baseUrl.trim().replaceFirst("/+$", "");
        URI uri;
        try {
            uri = new URI(base);
        } catch (URISyntaxException e) {
            throw new IllegalArgumentException("Enter a valid API base URL.");
        }
        String host = uri.getHost();
        boolean local = "localhost".equalsIgnoreCase(host) || "127.0.0.1".equals(host)
                || "[::1]".equals(host) || "::1".equals(host);
        if (host == null || uri.getRawUserInfo() != null || uri.getRawQuery() != null
                || uri.getRawFragment() != null || uri.getPort() > 65535 || uri.getPort() == 0
                || !("https".equals(uri.getScheme()) || (local && "http".equals(uri.getScheme())))) {
            throw new IllegalArgumentException(
                    "Use an HTTPS base URL without credentials, query or fragment. HTTP is allowed on localhost.");
        }
        if (base.endsWith("/chat/completions") || base.endsWith("/models")) {
            throw new IllegalArgumentException("Enter the API base URL, for example https://api.openai.com/v1.");
        }
        url = base;
        headers = parseHeaders(customHeaders);

        Set<String> ids = new LinkedHashSet<>();
        if (modelIds != null) {
            for (String item : modelIds.split("[,\\r\\n]")) {
                String id = item.trim();
                if (id.isEmpty()) continue;
                if (id.matches(".*[\\s\\p{Cntrl}].*")) {
                    throw new IllegalArgumentException("Separate model IDs with commas or new lines.");
                }
                ids.add(id);
            }
        }
        StringBuilder list = new StringBuilder();
        for (String id : ids) {
            if (list.length() > 0) list.append(',');
            list.append(id);
        }
        models = list.toString();
    }

    private static Map<String, String> parseHeaders(String raw) {
        Map<String, String> parsed = new LinkedHashMap<>();
        if (raw == null) return parsed;
        for (String item : raw.split("[,\\r\\n]+")) {
            String pair = item.trim();
            if (pair.isEmpty()) continue;
            int colon = pair.indexOf(':');
            if (colon <= 0) {
                throw new IllegalArgumentException("Headers must be 'Name: value' pairs.");
            }
            String name = pair.substring(0, colon).trim();
            String value = pair.substring(colon + 1).trim();
            if (!name.matches("[A-Za-z0-9-]+") || value.isEmpty() || value.matches(".*[\\r\\n\\x00].*")) {
                throw new IllegalArgumentException("Invalid header: " + name);
            }
            parsed.put(name, value);
        }
        return parsed;
    }

    Map<String, String> headersForRequest(String sessionId) {
        if (sessionId == null || sessionId.isEmpty()) return headers;
        for (String k : headers.keySet()) {
            if (SESSION_HEADER.equalsIgnoreCase(k)) return headers;
        }
        String host;
        try {
            host = new URI(url).getHost();
        } catch (URISyntaxException e) {
            return headers;
        }
        if (host == null) return headers;
        String lower = host.toLowerCase(Locale.ROOT);
        if (!lower.equals("opencode.ai") && !lower.endsWith(".opencode.ai")) return headers;
        Map<String, String> merged = new LinkedHashMap<>(headers);
        merged.put(SESSION_HEADER, sessionId);
        return merged;
    }

    void apply(Map<String, String> env, String apiKey, String sessionId) {
        env.put("AGY_LLM_GATEWAY_URL", url);
        env.put("AGY_LLM_GATEWAY_WIRE_PROTOCOL", "openai");
        env.put("AGY_LLM_GATEWAY_API_KEY", apiKey);
        if (models.isEmpty()) env.remove("AGY_LLM_GATEWAY_MODELS");
        else env.put("AGY_LLM_GATEWAY_MODELS", models);

        Map<String, String> requestHeaders = headersForRequest(sessionId);
        if (requestHeaders.isEmpty()) {
            env.remove("AGY_LLM_GATEWAY_HEADERS");
        } else {
            StringBuilder out = new StringBuilder();
            for (Map.Entry<String, String> e : requestHeaders.entrySet()) {
                if (out.length() > 0) out.append('\n');
                out.append(e.getKey()).append(": ").append(e.getValue());
            }
            env.put("AGY_LLM_GATEWAY_HEADERS", out.toString());
        }
    }
}
