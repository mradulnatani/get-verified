(function () {
    "use strict";

    const batchId = window.PREVIEW_BATCH_ID;
    const statusEl = document.getElementById("emailStatus");
    const sendAllBtn = document.getElementById("sendAllBtn");
    const retryFailedBtn = document.getElementById("retryFailedBtn");
    const sendTestBtn = document.getElementById("sendTestBtn");
    const progressWrap = document.getElementById("progressWrap");
    const progressFill = document.getElementById("progressFill");
    const progressText = document.getElementById("progressText");

    let pollTimer = null;

    function setStatus(msg, isError = false) {
        statusEl.textContent = msg;
        statusEl.className = "status-msg " + (isError ? "err" : "ok");
    }

    function applyStatusPayload(data) {
        if (data.counts) {
            document.getElementById("statTotal").textContent = data.counts.total;
            document.getElementById("statSent").textContent = data.counts.sent;
            document.getElementById("statFailed").textContent = data.counts.failed;
            document.getElementById("statPending").textContent = data.counts.pending;
            retryFailedBtn.disabled = data.counts.failed === 0;
        }

        if (Array.isArray(data.items)) {
            data.items.forEach((item) => {
                const badge = document.querySelector(`[data-badge="${item.index}"]`);
                if (badge) {
                    const st = item.status || "pending";
                    badge.className = `badge badge-${st}`;
                    badge.textContent = st.charAt(0).toUpperCase() + st.slice(1);
                }
                const errEl = document.querySelector(`[data-error="${item.index}"]`);
                if (errEl) {
                    errEl.textContent = item.error || "";
                }
            });
        }

        if (data.job) {
            progressWrap.style.display = "block";
            const pct = data.job.total > 0 ? Math.round((data.job.processed / data.job.total) * 100) : 0;
            progressFill.style.width = pct + "%";
            progressText.textContent = data.job.running
                ? `Sending... ${data.job.processed}/${data.job.total} (Sent: ${data.job.sent}, Failed: ${data.job.failed})`
                : `Finished: ${data.job.sent} sent, ${data.job.failed} failed.` + (data.job.error ? ` Error: ${data.job.error}` : "");
            if (!data.job.running) {
                stopPolling();
                sendAllBtn.disabled = false;
                setStatus(data.job.error ? `Stopped with error: ${data.job.error}` : "Email job complete.", !!data.job.error);
            }
        }
    }

    async function pollStatus() {
        try {
            const res = await fetch(`/api/batches/${encodeURIComponent(batchId)}/email-status`);
            if (!res.ok) return;
            const data = await res.json();
            applyStatusPayload(data);
        } catch (_err) {
            // Transient poll failure; keep retrying
        }
    }

    function startPolling() {
        stopPolling();
        pollStatus();
        pollTimer = setInterval(pollStatus, 1500);
    }

    function stopPolling() {
        if (pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
        }
    }

    async function triggerSend(retryFailed) {
        const payload = {
            subject: document.getElementById("emailSubject").value,
            body: document.getElementById("emailBody").value,
            email_column: document.getElementById("emailColumn").value,
            retry_failed: retryFailed,
        };
        sendAllBtn.disabled = true;
        retryFailedBtn.disabled = true;
        setStatus(retryFailed ? "Starting retry..." : "Starting email delivery...");

        try {
            const res = await fetch(`/api/batches/${encodeURIComponent(batchId)}/send-emails`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok || data.status !== "ok") {
                throw new Error(data.message || "Could not start email job.");
            }
            startPolling();
        } catch (err) {
            setStatus(err.message, true);
            sendAllBtn.disabled = false;
            pollStatus();
        }
    }

    sendAllBtn.addEventListener("click", () => triggerSend(false));
    retryFailedBtn.addEventListener("click", () => triggerSend(true));

    sendTestBtn.addEventListener("click", async () => {
        const toEmail = document.getElementById("testEmailInput").value.trim();
        if (!toEmail) {
            setStatus("Enter a test email address first.", true);
            return;
        }
        sendTestBtn.disabled = true;
        setStatus(`Sending test email to ${toEmail}...`);
        try {
            const res = await fetch(`/api/batches/${encodeURIComponent(batchId)}/test-email`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    to_email: toEmail,
                    subject: document.getElementById("emailSubject").value,
                    body: document.getElementById("emailBody").value,
                }),
            });
            const data = await res.json();
            if (!res.ok || data.status !== "ok") {
                throw new Error(data.message || "Test email failed.");
            }
            setStatus(data.message);
        } catch (err) {
            setStatus(err.message, true);
        } finally {
            sendTestBtn.disabled = false;
        }
    });
})();
