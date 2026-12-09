# YouTube cookies: an owner's guide

## Why this is needed

YouTube checks where each request comes from. From a data-centre server, like the AWS server ClipHeist runs on, it
often answers "Sign in to confirm you're not a bot" for ordinary videos. It still hands over some very popular ones.
No yt-dlp setting gets past this. Two things do:

- the cookies of a signed-in YouTube account (this guide), or
- a home or residential internet address (`PEAKCUT_YT_PROXIES` in `backend/.env`; see the end of this guide).

Uploading the video file always works, with or without either of these.

## Use a spare Google account

Make a new Google account just for this. Never use your main account: YouTube can limit or close an account that
downloads a lot. Open youtube.com with it once and accept anything it asks, so the account is ready.

## Export the cookies

You need a computer with Chrome, Edge or Firefox.

1. Add the browser extension **Get cookies.txt LOCALLY**. In the extension's settings, allow it in private
   (incognito) windows.
2. Open a **private window**. Go to youtube.com and sign in with the spare account. Keep only that one tab open.
3. In that same tab, go to `https://www.youtube.com/robots.txt`.
4. Click the extension's icon and export the cookies for youtube.com. Keep the format **Netscape**. You get a file
   called something like `youtube.com_cookies.txt`.
5. **Close the private window straight away.** Do not sign out first: signing out cancels the cookies you just
   exported. Do not open that account in a normal window again, or YouTube may replace the cookies.

## Put them in ClipHeist

1. Sign in to ClipHeist as an admin.
2. Open Settings, then Connected apps. Find **YouTube links** and press **Add cookies** (or **Replace**).
3. Open the exported file in a text editor, copy all of it, paste it into the box and press **Save**.

From that moment every YouTube download uses the cookies. Any video YouTube refused earlier is tried again at once.
The cookies file is kept only on the server (`youtube-cookies.txt` in the data folder, readable only by ClipHeist) and
is never sent back to the page.

To stop using them, press **Remove**.

## When YouTube links fail again

Cookies stop working after a while, usually a few weeks, or sooner if the account is used in a browser again. When
YouTube links start showing "One quick step to get this video" again, export fresh cookies the same way and press
**Replace**.

The same card shows admins what YouTube really said (the "What YouTube said" line). Settings, Connected apps, YouTube
links also shows the last refusal. If it still says "Sign in to confirm you're not a bot" right after you saved fresh
cookies, YouTube is refusing the account too: make another spare account, or use a home or residential address.

## How refusals are handled

- YouTube refuses one video at a time. A refused video is turned away for 3 minutes, and other videos are still
  tried.
- Only when 3 different videos in a row get the bot check does ClipHeist stop asking YouTube for every link, and then
  for 3 minutes.
- Saving or removing cookies ends every one of these waits at once.
- The real error from YouTube goes to the server log (lines starting `[youtube]` and `[yt-dlp]`, see
  `docker compose logs app`) and to the video's `error.log`.
- YouTube clips are always made on the server, never on the Modal clip maker: YouTube refuses Modal's addresses too,
  and the cookies stay on the server. Twitch and Kick clips still use Modal.

## The other way: a home or residential address

Set `PEAKCUT_YT_PROXIES=http://<address>:<port>` (several can be given, comma-separated) in `backend/.env` on the
server, then restart the app (`docker compose up -d`). ClipHeist tries YouTube through it only after the server's own
address is refused. A paid residential proxy works, and so does a small proxy on a computer at home reached over
Tailscale. Cookies and a proxy can be used together.

## The no-cookies way: Webshare proxies (recommended)

1. Make a Webshare account (webshare.io) and buy a **residential** plan (pay as you go, a few GB is plenty to start;
   data-centre proxies are cheaper but YouTube refuses most of them, just as it refuses this server).
2. In Webshare's dashboard open **API**, **API Keys**, and create a key.
3. On the server, add `PEAKCUT_WEBSHARE_KEY=<the key>` to `backend/.env`, then `sudo docker compose up -d`.

ClipHeist fetches the proxy list itself and keeps it fresh. When YouTube refuses the server, each video is tried
through up to 4 different addresses (`PEAKCUT_YT_PROXY_TRIES`). Once an address gets through, the proxies are asked
first for the next videos, so nobody waits to be refused. An admin sees how many addresses are in use under
Settings, Connected apps, YouTube links. Each video's page and the video file come through the same address, which
YouTube requires.

Bandwidth: a downloaded video counts against the plan. A one-hour 720p video is roughly 0.5 to 1 GB.

A video that every way refused is not failed at once: it waits and asks again three times (about five minutes in
all) with a countdown on its card, and only then shows the upload-the-file option.
