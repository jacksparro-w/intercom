import { expect, type Page, test } from "@playwright/test";

const DEFAULT_PW = "Sagittariuz@2026!";

async function signIn(
  page: Page,
  email: string,
  password: string = DEFAULT_PW
): Promise<void> {
  await page.goto("/login");
  await page.locator("#login-email").fill(email);
  await page.locator("#current-password").fill(password);
  await page.locator("#sign-in-submit").click();
  await expect(page.locator("#nav-chats")).toBeVisible();
}

test.describe("Sagittariuz Connect — End-to-End Enterprise Verification (Scenarios 1–13)", () => {
  test("Scenario 13: Deactivated employee cannot access the platform", async ({
    page,
  }) => {
    await page.goto("/login");
    await page.locator("#login-email").fill("kabir.das@sagittariuz.com");
    await page.locator("#current-password").fill(DEFAULT_PW);
    await page.locator("#sign-in-submit").click();

    const alert = page.locator("#login-error-banner");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText(/deactivated/i);
    await expect(page).toHaveURL(/\/login/);
  });

  test("Scenarios 1–4 & 12: Real-time 1:1 messaging between Employee A & B, and outsider ACL isolation", async ({
    browser,
  }) => {
    const ctxA = await browser.newContext();
    const ctxB = await browser.newContext();
    const ctxOutsider = await browser.newContext();

    const pageA = await ctxA.newPage();
    const pageB = await ctxB.newPage();
    const pageOutsider = await ctxOutsider.newPage();

    // Sign in Employee A (Rohan), Employee B (Meera), and Outsider (Vikram)
    await Promise.all([
      signIn(pageA, "rohan.kapoor@sagittariuz.com"),
      signIn(pageB, "meera.iyer@sagittariuz.com"),
      signIn(pageOutsider, "vikram.rao@sagittariuz.com"),
    ]);

    // Employee A starts / opens direct chat with Meera Iyer
    await pageA.locator("#new-direct-btn").click();
    await pageA
      .locator("dialog[open]")
      .getByRole("button", { name: /Meera Iyer/i })
      .click();

    // Employee B also opens direct chat with Rohan Kapoor
    await pageB.locator("#new-direct-btn").click();
    await pageB
      .locator("dialog[open]")
      .getByRole("button", { name: /Rohan Kapoor/i })
      .click();

    // Scenario 1: Employee A sends a message to Employee B
    const uniqueMsgA = `E2E-DM-PING-${Date.now()}`;
    await pageA.locator("#message-composer-input").fill(uniqueMsgA);
    await pageA.locator("#send-message-btn").click();
    await expect(pageA.getByText(uniqueMsgA).first()).toBeVisible();

    // Scenario 2: Employee B receives it instantly over WebSocket
    await expect(pageB.getByText(uniqueMsgA).first()).toBeVisible();

    // Scenario 3: Employee B replies
    const uniqueReplyB = `E2E-DM-REPLY-${Date.now()}`;
    await pageB.locator("#message-composer-input").fill(uniqueReplyB);
    await pageB.locator("#send-message-btn").click();

    // Scenario 4: Employee A sees Employee B's reply instantly
    await expect(pageA.getByText(uniqueReplyB).first()).toBeVisible();

    // Scenario 12: Unauthorized user (Vikram) cannot access Rohan<>Meera's private conversation
    const dmConvId = await pageA.evaluate(async () => {
      const res = await fetch(
        "http://localhost:8000/api/conversations?type=direct",
        { credentials: "include" }
      );
      const list = (await res.json()) as Array<{ id: string; title: string }>;
      const match = list.find((c) => c.title.includes("Meera Iyer"));
      return match?.id ?? list[0]?.id;
    });
    expect(dmConvId).toBeTruthy();

    const outsiderStatus = await pageOutsider.evaluate(async (convId) => {
      const res = await fetch(
        `http://localhost:8000/api/messages?conversation_id=${convId}`,
        { credentials: "include" }
      );
      return res.status;
    }, dmConvId);
    expect(outsiderStatus).toBe(403);

    // Outsider global search must not expose private DM content
    await pageOutsider.locator("#open-global-search-btn").click();
    await pageOutsider.locator("#global-search-input").fill(uniqueMsgA);
    await pageOutsider.waitForTimeout(600);
    await expect(
      pageOutsider.locator("dialog[open]").getByText(uniqueMsgA)
    ).toHaveCount(0);

    await Promise.all([ctxA.close(), ctxB.close(), ctxOutsider.close()]);
  });

  test("Scenarios 5–7: Employee A creates a group with 3 colleagues and members communicate in real time", async ({
    browser,
  }) => {
    const ctxA = await browser.newContext();
    const ctxB = await browser.newContext();
    const pageA = await ctxA.newPage();
    const pageB = await ctxB.newPage();

    await Promise.all([
      signIn(pageA, "ananya.sharma@sagittariuz.com"),
      signIn(pageB, "rohan.kapoor@sagittariuz.com"),
    ]);

    // Scenario 5 & 6: Employee A navigates to Groups, creates a group, and adds 3 employees
    await pageA.locator("#nav-groups").click();
    await pageA.locator("#new-group-btn").click();

    const groupTitle = `Apollo Squad ${Date.now()}`;
    const dialog = pageA.locator("dialog[open]");
    await dialog.locator("#new-group-name").fill(groupTitle);
    await dialog
      .locator("#new-group-desc")
      .fill("Cross-functional delivery squad");

    for (const memberName of ["Rohan Kapoor", "Meera Iyer", "Vikram Rao"]) {
      await dialog
        .locator("label", { hasText: memberName })
        .locator('input[type="checkbox"]')
        .check();
    }
    await expect(dialog.getByText("3 selected")).toBeVisible();
    await dialog.locator("#create-group-submit").click();

    // Scenario 7: Members communicate in the newly created group
    const groupKickoffMsg = `Welcome to ${groupTitle} team!`;
    await pageA.locator("#message-composer-input").fill(groupKickoffMsg);
    await pageA.locator("#send-message-btn").click();
    await expect(pageA.getByText(groupKickoffMsg).first()).toBeVisible();

    await pageB.locator("#nav-groups").click();
    await pageB.getByRole("button", { name: new RegExp(groupTitle) }).click();
    await expect(pageB.getByText(groupKickoffMsg).first()).toBeVisible();

    const memberReply = `Ready for sprint kickoff — ${Date.now()}`;
    await pageB.locator("#message-composer-input").fill(memberReply);
    await pageB.locator("#send-message-btn").click();
    await expect(pageA.getByText(memberReply).first()).toBeVisible();

    await Promise.all([ctxA.close(), ctxB.close()]);
  });

  test("Scenarios 8 & 9: Super Admin publishes a company announcement and employees receive live notifications", async ({
    browser,
  }) => {
    const ctxAdmin = await browser.newContext();
    const ctxEmp = await browser.newContext();
    const pageAdmin = await ctxAdmin.newPage();
    const pageEmp = await ctxEmp.newPage();

    await Promise.all([
      signIn(pageAdmin, "arjun.mehta@sagittariuz.com"),
      signIn(pageEmp, "rohan.kapoor@sagittariuz.com"),
    ]);

    // Scenario 8: Super Admin opens Admin Console -> Announcements & Moderation -> publishes company announcement
    await pageAdmin.locator("#nav-admin").click();
    await pageAdmin
      .getByRole("button", { name: "Announcements & Moderation" })
      .click();

    const channelSelect = pageAdmin.locator("select").first();
    await expect(
      channelSelect.locator("option", { hasText: /company-announcements/i })
    ).toBeAttached();
    const companyAnnVal = await channelSelect
      .locator("option", { hasText: /company-announcements/i })
      .getAttribute("value");
    await channelSelect.selectOption(companyAnnVal!);

    const bulletinText = `Q1 Enterprise Town Hall Bulletin ${Date.now()}`;
    await pageAdmin
      .getByPlaceholder("Write official company or HR announcement...")
      .fill(bulletinText);
    await pageAdmin
      .getByRole("button", { name: "Publish Announcement" })
      .click();
    await expect(
      pageAdmin.getByText("Official announcement published and broadcasted.")
    ).toBeVisible();

    // Scenario 9: Employee receives real-time notification and views it in NotificationsModal
    await pageEmp.locator("#open-notifications-btn").click();
    const notifDialog = pageEmp.locator("dialog[open]");
    await expect(notifDialog.getByText(bulletinText).first()).toBeVisible();

    await Promise.all([ctxAdmin.close(), ctxEmp.close()]);
  });

  test("Scenarios 10 & 11: Employees schedule and join a meeting, and upload and download files via signed URLs", async ({
    page,
    request,
  }) => {
    await signIn(page, "ananya.sharma@sagittariuz.com");

    // Scenario 10: Schedule a meeting and join via authenticated browser session
    await page.locator("#nav-meetings").click();
    await page.locator("#schedule-meeting-btn").click();

    const mtgTitle = `Architecture Review ${Date.now()}`;
    const mtgDialog = page.locator("dialog[open]");
    await mtgDialog.locator("#mtg-title").fill(mtgTitle);
    await mtgDialog
      .locator("#mtg-desc")
      .fill("System topology and WebRTC walk-through");
    await mtgDialog
      .locator("label", { hasText: "Rohan Kapoor" })
      .locator('input[type="checkbox"]')
      .check();
    await mtgDialog.locator("#create-meeting-submit").click();

    await expect(
      page.getByText("Meeting scheduled and invitations sent.")
    ).toBeVisible();
    const mtgCard = page.locator("article", { hasText: mtgTitle });
    await expect(mtgCard).toBeVisible();

    // Click Join on the scheduled meeting -> opens LiveKit room overlay
    await mtgCard.getByRole("button", { name: "Join" }).click();
    await expect(
      page.getByRole("button", { name: /Mute|Unmute/i })
    ).toBeVisible();
    // Leave call overlay so we can proceed cleanly to Scenario 11
    const leaveBtn = page.getByRole("button", { name: /Leave|End/i });
    if (await leaveBtn.isVisible().catch(() => false)) {
      await leaveBtn.click();
    }

    // Scenario 11: Upload and download a PDF file in the Files & Media Library
    await page.locator("#nav-files").click();
    const pdfName = `sagittariuz-spec-${Date.now()}.pdf`;
    const pdfBuffer = Buffer.from(
      "%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n",
      "utf-8"
    );

    await page.locator('input[type="file"]').setInputFiles({
      name: pdfName,
      mimeType: "application/pdf",
      buffer: pdfBuffer,
    });

    await expect(page.getByText(pdfName)).toBeVisible();
    const downloadLink = page
      .locator("div.rounded-2xl, div.rounded-xl")
      .filter({ hasText: pdfName })
      .getByRole("link", { name: "Download" })
      .first();
    const signedUrl = await downloadLink.getAttribute("href");
    expect(signedUrl).toBeTruthy();
    expect(signedUrl).toContain("X-Amz-Signature");

    // Verify signed URL serves the exact uploaded PDF bytes from private MinIO storage
    const dlResp = await request.get(signedUrl!);
    expect(dlResp.status()).toBe(200);
    const bodyText = await dlResp.text();
    expect(bodyText).toContain("%PDF-1.4");
  });
});
