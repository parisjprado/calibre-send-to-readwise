# Send to Readwise (Calibre Plugin)

A lightweight [Calibre](https://calibre-ebook.com/) plugin for uploading DRM-free EPUB books directly from your Calibre library to [Readwise Books](https://readwise.io/books) using the [Readwise Books API](https://readwise.io/books_api).

## Features

- **Upload selected books or your entire library** directly from Calibre's toolbar.
- **Multiple Readwise accounts**: add as many Readwise access tokens as you need in Settings, give each one a custom name, and pick which account to upload to from a dropdown in the upload dialog.
- **Per-account upload tracking**: tracks uploaded books independently per account so uploading a book to one account does not skip it for another, while avoiding accidental re-uploads (with an optional **Re-upload book files** checkbox when needed).
- **Inline token verification**: test each Readwise access token directly from the plugin settings dialog.
- **Shelf selection**: choose the default Readwise Books shelf (`Want to Read`, `Currently Reading`, `Finished`, or `Did Not Finish`) for uploaded books.
- **Theme-aware toolbar icon**: automatically uses a white transparent Readwise icon in dark mode and a black transparent icon in light mode.

## Requirements

- **Calibre 6.2.1 or newer** (Windows, macOS, or Linux)
- A **Readwise Books** account and personal access token from [readwise.io/access_token](https://readwise.io/access_token)
- **DRM-free EPUB** files (Readwise Books API accepts `.epub` files up to 500 MB)

## Installation

1. Download `SendToReadwise.zip` from the [Releases](https://github.com/parisjprado/calibre-send-to-readwise/releases) page (or build it from source—see below).
2. Open Calibre and go to **Preferences → Plugins → Load plugin from file**.
3. Select `SendToReadwise.zip`, confirm the installation prompt, and add **Send to Readwise** to your main toolbar when asked.
4. Restart Calibre.

## Configuration & Usage

1. Click **Send to Readwise** in the Calibre toolbar (or open **Preferences → Plugins → User interface action plugins → Send to Readwise → Customize plugin**) and click **Configure**.
2. Visit [readwise.io/access_token](https://readwise.io/access_token) to copy your Readwise access token.
3. Enter a friendly **Account Name** (for example, your own name or another household member's name) and paste the corresponding **Readwise Token**.
4. Click **+ Add Account** to add additional Readwise accounts if desired, optionally click **Test** to verify each token, and click **OK**.
5. Select one or more books in Calibre, click **Send to Readwise**, choose the destination account from the **Account** dropdown, choose **Upload selected books** or **Upload all books**, and click **Start**.

## Notes on Readwise Books API Limits

- **Format**: Only `.epub` files are supported by the Readwise Books upload endpoint. Books without an EPUB format are skipped and reported in the log table.
- **File size**: Maximum 500 MB per EPUB file.
- **Rate limit**: Readwise Books currently limits API uploads to **10 EPUB uploads per hour** per account. If you queue more than 10 books, the plugin warns you beforehand and stops cleanly if a `429` rate-limit response is returned so you can resume later without re-uploading already completed books.

## Building from Source

To build `SendToReadwise.zip` locally:

```bash
python3 build.py
```

Or install directly into Calibre from a local checkout using Calibre's CLI:

```bash
calibre-customize -b .
```

## Acknowledgments

This plugin was directly inspired by the [BookFusion Calibre plugin](https://github.com/BookFusion/calibre-plugin). Many thanks to the BookFusion developers for making their plugin open source and providing such a clear reference for Calibre upload workflows and UI structure.

Thanks also to Kovid Goyal and the [Calibre Plugin Documentation](https://manual.calibre-ebook.com/creating_plugins.html), as well as the Readwise team for publishing the [Readwise Books API](https://readwise.io/books_api), both of which made putting this plugin together straightforward.

*This is an unofficial community plugin and is not affiliated with or endorsed by Readwise.*

## License

Licensed under the [GNU General Public License v3.0](LICENSE) (GPL-3.0).
