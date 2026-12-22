/**
 * ==============================================================================
 * TI Studio Pro — Bug Report & Feedback Collector Webhook (Google Apps Script)
 * ==============================================================================
 * 
 * SETUP INSTRUCTIONS:
 * 1. Open your Google Sheet ("TI Studio Pro — Bug Reports & Feedback").
 * 2. In the Google Sheet, open the top menu: Extensions > Apps Script.
 * 3. Replace all code in Code.gs with this file, and click Save (💾).
 * 4. Click "Deploy" (top right) > "Manage deployments".
 * 5. Click the Edit pencil icon (✏️) on the Active deployment:
 *    - Version: select "New version"
 *    - Click "Deploy" (Done).
 * 
 * FEATURES:
 * - Automatically saves screenshots & files into "TI Studio Pro Bug Attachments" in Google Drive.
 * - Formats Column G as 1-click clickable `=HYPERLINK` or Rich Text links.
 * - Adds a custom menu in Google Sheets: "📁 Bug Tracker" to open the Drive folder or format links.
 * - Optional email notification with direct links to the screenshots.
 * ==============================================================================
 */

var DRIVE_FOLDER_NAME = "TI Studio Pro Bug Attachments";
var SEND_EMAIL_NOTIFICATION = true; // Set to true to receive an email on every submission

function doPost(e) {
  try {
    var contents = e.postData.contents;
    var data = JSON.parse(contents);

    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    ensureHeaders(sheet);

    // 1. Process and save attachments in Google Drive
    var driveFolder = getOrCreateFolder(DRIVE_FOLDER_NAME);
    var savedFiles = [];

    var attachments = data.attachments || [];
    for (var i = 0; i < attachments.length; i++) {
      var att = attachments[i];
      if (att && att.data_base64) {
        try {
          var decoded = Utilities.base64Decode(att.data_base64);
          var mime = att.mime_type || "application/octet-stream";
          var fname = (att.filename || ("attachment_" + (i + 1)))
            .replace(/[^a-zA-Z0-9._-]/g, "_");
          
          var timestamp = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyyMMdd_HHmmss");
          var fullFileName = timestamp + "_" + fname;

          var blob = Utilities.newBlob(decoded, mime, fullFileName);
          var file = driveFolder.createFile(blob);
          
          // Make file viewable by anyone with link
          try {
            file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
          } catch(shareErr) {}

          var fileUrl = file.getUrl();
          savedFiles.push({
            name: fname,
            url: fileUrl,
            fileId: file.getId()
          });
        } catch(attErr) {
          savedFiles.push({
            name: (att.filename || "file") + " (Failed)",
            url: "",
            error: attErr.message
          });
        }
      }
    }

    // 2. Format diagnostics
    var diag = data.diagnostics || {};
    var diagText = [
      "OS: " + (diag.os || "N/A"),
      "Python: " + (diag.python_version || "N/A"),
      "Arch: " + (diag.architecture || "N/A"),
      "Treasury: " + (diag.active_treasury || "N/A")
    ].join(" | ");

    if (diag.recent_logs && diag.recent_logs.length > 0) {
      diagText += "\n--- Logs ---\n" + diag.recent_logs.slice(-15).join("\n");
    }

    // 3. Append row into Google Sheet
    var rowData = [
      new Date(),
      "New",
      data.issue_type || "Bug",
      data.module || "General",
      data.title || "No Title",
      data.description || "No Description",
      savedFiles.length > 0 ? "Saving links..." : "No Attachments",
      data.app_version || "3.4.4",
      data.user_name || "Anonymous",
      data.user_email || "N/A",
      diag.active_treasury || "N/A",
      diagText
    ];

    sheet.appendRow(rowData);
    var rowNum = sheet.getLastRow();

    // 4. Format Column G as clean clickable link(s)
    if (savedFiles.length > 0) {
      var attCell = sheet.getRange(rowNum, 7);
      if (savedFiles.length === 1 && savedFiles[0].url) {
        // Single file: direct HYPERLINK formula
        attCell.setFormula('=HYPERLINK("' + savedFiles[0].url + '", "🖼️ ' + savedFiles[0].name.replace(/"/g, '""') + '")');
      } else {
        // Multi-file: rich text with individual clickable links
        var builder = SpreadsheetApp.newRichTextValue();
        var fullText = "";
        var linkRuns = [];
        for (var k = 0; k < savedFiles.length; k++) {
          var item = savedFiles[k];
          var label = (item.url ? "🖼️ " : "⚠️ ") + item.name;
          var start = fullText.length;
          fullText += (k > 0 ? "\n" : "") + label;
          var end = fullText.length;
          if (item.url) {
            linkRuns.push({
              start: k > 0 ? start + 1 : start,
              end: end,
              url: item.url
            });
          }
        }
        builder.setText(fullText);
        for (var k = 0; k < linkRuns.length; k++) {
          builder.setLinkUrl(linkRuns[k].start, linkRuns[k].end, linkRuns[k].url);
        }
        attCell.setRichTextValue(builder.build());
      }
    }

    // 5. Optional Email Notification
    if (SEND_EMAIL_NOTIFICATION) {
      try {
        var email = Session.getActiveUser().getEmail();
        if (email) {
          var subject = "[TI Studio Pro] New " + (data.issue_type || "Issue") + ": " + (data.title || "Untitled");
          var emailLinks = savedFiles.map(function(f) { return "- " + f.name + ": " + f.url; }).join("\n");
          var body = "A new issue has been submitted via TI Studio Pro:\n\n" +
            "Type: " + (data.issue_type || "Bug") + "\n" +
            "Module: " + (data.module || "General") + "\n" +
            "Title: " + (data.title || "Untitled") + "\n" +
            "Submitter: " + (data.user_name || "Anonymous") + " (" + (data.user_email || "N/A") + ")\n" +
            "Treasury: " + (diag.active_treasury || "N/A") + "\n\n" +
            "DESCRIPTION:\n" + (data.description || "N/A") + "\n\n" +
            "ATTACHMENTS (GOOGLE DRIVE):\n" + (emailLinks || "None") + "\n\n" +
            "Google Sheet: " + SpreadsheetApp.getActiveSpreadsheet().getUrl();

          MailApp.sendEmail(email, subject, body);
        }
      } catch(emailErr) {}
    }

    return ContentService
      .createTextOutput(JSON.stringify({
        status: "success",
        message: "Bug report registered successfully! Issue ID: #" + rowNum,
        issue_id: rowNum
      }))
      .setMimeType(ContentService.MimeType.JSON);

  } catch (error) {
    return ContentService
      .createTextOutput(JSON.stringify({
        status: "error",
        message: error.toString()
      }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function doGet(e) {
  return ContentService
    .createTextOutput(JSON.stringify({
      status: "ready",
      message: "TI Studio Pro Bug Reporting Webhook is active and listening for POST requests."
    }))
    .setMimeType(ContentService.MimeType.JSON);
}

function ensureHeaders(sheet) {
  if (sheet.getLastRow() === 0) {
    var headers = [
      "Timestamp", "Status", "Issue Type", "Module", "Subject / Title",
      "Description", "Attachments (Drive Links)", "App Version",
      "Submitter Name", "Submitter Email", "Treasury", "Diagnostics"
    ];
    sheet.appendRow(headers);
    var range = sheet.getRange(1, 1, 1, headers.length);
    range.setFontWeight("bold");
    range.setBackground("#1e293b");
    range.setFontColor("#38bdf8");
    sheet.setFrozenRows(1);
  }
}

function getOrCreateFolder(folderName) {
  var folders = DriveApp.getFoldersByName(folderName);
  if (folders.hasNext()) {
    return folders.next();
  }
  return DriveApp.createFolder(folderName);
}

/**
 * Custom Menu inside Google Sheets for 1-click access
 */
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("📁 Bug Tracker")
    .addItem("📂 Open Google Drive Attachments Folder", "openDriveFolderModal")
    .addItem("🔗 Convert Raw Text Links to Clickable Hyperlinks", "formatAllExistingLinks")
    .addToUi();
}

/**
 * Converts existing raw text links in Column G to clean, clickable hyperlinks
 */
function formatAllExistingLinks() {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  var lastRow = sheet.getLastRow();
  if (lastRow <= 1) return;

  var range = sheet.getRange(2, 7, lastRow - 1, 1);
  var values = range.getValues();

  var updatedCount = 0;
  for (var i = 0; i < values.length; i++) {
    var val = String(values[i][0] || "").trim();
    if (!val || val.indexOf("https://drive.google.com") === -1) continue;

    // Check if cell has formula already
    var cell = sheet.getRange(i + 2, 7);
    if (cell.getFormula()) continue;

    // Extract URL
    var match = val.match(/(https:\/\/drive\.google\.com\/[^\s]+)/);
    if (match) {
      var url = match[1];
      var namePart = val.split(":")[0].trim();
      if (!namePart || namePart.indexOf("http") === 0) {
        namePart = "Screenshot";
      }
      cell.setFormula('=HYPERLINK("' + url + '", "🖼️ ' + namePart.replace(/"/g, '""') + '")');
      updatedCount++;
    }
  }

  SpreadsheetApp.getUi().alert("Done! Formatted " + updatedCount + " attachment link(s) into clickable hyperlinks.");
}

/**
 * Displays a popup with a direct button to the Google Drive folder
 */
function openDriveFolderModal() {
  var folder = getOrCreateFolder(DRIVE_FOLDER_NAME);
  var folderUrl = folder.getUrl();
  var html = '<div style="font-family:sans-serif;padding:15px;text-align:center;">' +
    '<h3 style="margin-top:0;">📁 Bug Attachments Folder</h3>' +
    '<p style="color:#555;font-size:14px;">All uploaded screenshots and evidentiary logs are stored in this Google Drive folder:</p>' +
    '<a href="' + folderUrl + '" target="_blank" style="display:inline-block;padding:10px 20px;background:#2563eb;color:#fff;text-decoration:none;border-radius:6px;font-weight:bold;margin-top:10px;">🚀 Open Folder in Google Drive</a>' +
    '</div>';
  var userInterface = HtmlService.createHtmlOutput(html).setWidth(400).setHeight(180);
  SpreadsheetApp.getUi().showModalDialog(userInterface, "Google Drive Attachments");
}
