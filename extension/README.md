# SmartBuyr browser extension

A Manifest V3 extension. On an Amazon.in or Flipkart product page it shows the price history your SmartBuyr server has recorded for that product, and a "Track this" button that starts tracking it. The toolbar popup shows the same for the current tab.

## Install (unpacked)

1. Open `chrome://extensions`, turn on Developer mode, choose "Load unpacked" and pick this folder.
2. Open the extension's options, enter your SmartBuyr API address and save. Chrome asks you to allow that one address.

## What it can access

- `storage`: the two addresses you enter in the options.
- `activeTab`: the address of the current tab, only when you click the toolbar icon.
- A content script on `amazon.in` and `flipkart.com`. It reads the page address and nothing else on the page.
- The SmartBuyr address you allow in the options (an optional host permission, requested at save time).

It sends SmartBuyr the store name and the product id as a clean store URL. It does not send cookies, the full page address, page contents or anything about you, and it loads no code from the network.

## Status

Tested in headless Chrome against a local page that imitates the stores' product URL patterns (`node extension/tests/run.cjs`, see the root README). It has not been run on the real Amazon.in or Flipkart sites, and it is not published to the Chrome Web Store.
