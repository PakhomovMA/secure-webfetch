/* macOS host only. libcurl owns CONNECT framing and native Negotiate.
 * The caller borrows a plain HTTP proxy tunnel until dmz_proxy_close(). */
#include <arpa/inet.h>
#include <curl/curl.h>
#include <stdio.h>
#include <string.h>

#define SET(option, value) do { if (curl_easy_setopt(c, option, value) != CURLE_OK) goto fail; } while (0)

void *dmz_proxy_open_v1(const char *proxy, const char *ip, int *fd, long *status) {
    struct in6_addr address;
    char url[96];
    *status = 0;
    curl_socket_t sock = CURL_SOCKET_BAD;
    if (strncmp(proxy, "http://", 7) != 0) return NULL;
    if (inet_pton(AF_INET, ip, &address) == 1)
        snprintf(url, sizeof(url), "http://%s:443/", ip);
    else if (inet_pton(AF_INET6, ip, &address) == 1)
        snprintf(url, sizeof(url), "http://[%s]:443/", ip);
    else return NULL;

    CURL *c = curl_easy_init();
    if (!c) return NULL;
    SET(CURLOPT_URL, url);
    SET(CURLOPT_PROXY, proxy);
    SET(CURLOPT_NOPROXY, "");
    SET(CURLOPT_HTTPPROXYTUNNEL, 1L);
    SET(CURLOPT_PROXYAUTH, (long)CURLAUTH_NEGOTIATE);
    SET(CURLOPT_PROXYUSERPWD, ":");
    SET(CURLOPT_CONNECT_ONLY, 1L);
    SET(CURLOPT_NOSIGNAL, 1L);
    SET(CURLOPT_TIMEOUT_MS, 6000L);
    CURLcode result = curl_easy_perform(c);
    if (curl_easy_getinfo(c, CURLINFO_HTTP_CONNECTCODE, status) != CURLE_OK ||
        result != CURLE_OK || *status != 200 ||
        curl_easy_getinfo(c, CURLINFO_ACTIVESOCKET, &sock) != CURLE_OK || sock == CURL_SOCKET_BAD)
        goto fail;
    *fd = sock;
    return c;
fail:
    curl_easy_cleanup(c);
    return NULL;
}

void dmz_proxy_close(void *c) {
    curl_easy_cleanup(c);
}
