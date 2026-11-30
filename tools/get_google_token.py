"""Run ONCE on your laptop:  python tools/get_google_token.py CLIENT_ID CLIENT_SECRET
Opens Google sign-in (choose the BuzzSutra Gmail + channel), then prints GOOGLE_REFRESH_TOKEN for GitHub secrets.
Uses only the Python standard library."""
import http.server, json, sys, urllib.parse, urllib.request, webbrowser

SCOPES = " ".join([
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",  # post comments
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
])
PORT = 8765
cid, secret = sys.argv[1], sys.argv[2]
redirect = f"http://localhost:{PORT}"
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
    "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
    "access_type": "offline", "prompt": "consent"})
code = {}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        code["v"] = q.get("code", [""])[0]
        self.send_response(200); self.end_headers()
        self.wfile.write(b"Done. You can close this tab and go back to the terminal.")

    def log_message(self, *a):
        pass


print("Opening browser... if it doesn't open, paste this URL:\n", url)
webbrowser.open(url)
srv = http.server.HTTPServer(("localhost", PORT), H)
while "v" not in code:
    srv.handle_request()
data = urllib.parse.urlencode({"code": code["v"], "client_id": cid, "client_secret": secret,
                               "redirect_uri": redirect, "grant_type": "authorization_code"}).encode()
tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data))
print("\nGOOGLE_REFRESH_TOKEN =", tok["refresh_token"])
