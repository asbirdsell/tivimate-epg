# TiviMate EPG

This XMLTV guide combines regional files with listings from [iptv-org/epg](https://github.com/iptv-org/epg) for Canadian, US and UK channels. Coverage varies by feed.

## EPG URL

```text
https://raw.githubusercontent.com/asbirdsell/tivimate-epg/main/guide.xml.gz
```

Only compressed guides are published. The uncompressed XML is temporary build data and is excluded from commits to avoid GitHub's per-file size limit.

For the provider-matched playlist use the [matched guide](https://raw.githubusercontent.com/asbirdsell/tivimate-epg/main/guide-matched.xml.gz).

## TiviMate setup

1. Open Settings → EPG → EPG sources → Add source.
2. Enter the URL above and save.
3. Open Settings → Playlists → your playlist → EPG sources, and enable the new source.
4. Open Settings → EPG → Update EPG.
5. For unmatched channels, open the channel's options → Assign EPG, then search for the channel name. Channel IDs must match your playlist for automatic assignment.

This repository supplies programme listings only, not TV streams.

## Refresh

The main workflow runs twice daily at 04:23 and 16:23 UTC, requests three days of listings, and can also be run manually from Actions → Refresh TV guide → Run workflow. Scheduled start times may be delayed by GitHub.

GitHub scheduled runs can be delayed. GitHub may disable scheduled workflows in public repositories after 60 days without repository activity; check Actions if updates stop.

The primary job downloads regional XMLTV files from [Open EPG](https://www.open-epg.com/app/guides.php) and [IPTV-EPG](https://iptv-epg.org/guides). It maps listings by region, name and station callsign. The scheduled job also collects Sky and TV Hebdo listings directly. Push builds use regional files and the last good guide for fast recovery. A failed regional download does not prevent the other sources from being used. Still-valid listings from the previous guide fill missing feeds and the current evening when new schedules begin on the next UTC date. Expired cached programmes are never used as new listings, and no programme dates are shifted to disguise old data.

`status.json` records regional feed results, fresh coverage, the number of channels with at least 24 hours of upcoming listings, retained cached coverage and a `degraded` flag. If usable coverage still fails validation, the previous published guide is preserved; it can eventually expire. `status-matched.json` also reports source timestamps, source ages and degraded coverage, so a new matched build cannot conceal an old source.

## Maintenance

- Edit `channels.xml` to change the channel selection.
- The generator is pinned to upstream commit `6a74973f1e0657184bf168e589a043ac66bac551`. Review upstream changes and update the workflow pin when sources change.
- Entries without an upstream XMLTV ID use a stable `TVPassport-<station-number>` or `TVPassport-<station-number>.ca` ID and generally need manual assignment.
- The daily supplemental job still uses TV Passport. Source availability and regional schedules may vary.

## Automatic ID matching

A separate feed with provider-compatible XMLTV IDs and channel-name aliases is published at:

```text
https://raw.githubusercontent.com/asbirdsell/tivimate-epg/main/guide-matched.xml.gz
```

The `Publish matched TV guide` workflow runs after every successful source refresh. `status-matched.json` records its publication status. The rules contain channel identifiers and names only; account credentials and stream URLs are not stored in this repository.

Provider IDs shared by different regional feeds cannot uniquely identify both schedules. A corrected private M3U playlist can assign the canonical IDs per channel. Blank IDs also require playlist correction when the player cannot match a display name.

## Gap coverage

The matched feed loads the main and supplemental XMLTV schedules. When they overlap, it chooses a single timeline, prioritizing current coverage and longer schedules. `channel-matches.json.gz.b64` contains compressed, credential-free matching rules. Exact names, callsigns and network aliases are preferred. Alternate regional/network feeds and shifted schedules are labelled approximate in programme descriptions.

Channels without published schedules receive explicit 24/7, event-channel or schedule-unavailable blocks rather than fabricated programme listings. These blocks identify the channel; they do not assert a current episode or live event. Provider IDs reused for multiple channels can still require a corrected private M3U playlist for unique per-channel assignment. Channel-name aliases are included for players supporting name matching.

Supplemental sources refresh daily via `Refresh extra channel guides`, and successful main or supplemental downloads rebuild the matched feed. See `status-matched.json` for actual coverage by type and region.
