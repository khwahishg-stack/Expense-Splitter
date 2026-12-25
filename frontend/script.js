// RoomSplit — Hostel Expense Management & Bill Splitting Application
// Vanilla JS client backed by the Flask REST API via fetch()

document.addEventListener("DOMContentLoaded", () => {
    const API_BASE = "/api";

    // -----------------------------------------------------------------------
    // Utility Helpers: Money (Integer Paise) & Dates
    // -----------------------------------------------------------------------
    const CURRENCY_SYMBOLS = {
        INR: "₹",
        USD: "$",
        EUR: "€",
        GBP: "£"
    };

    function todayISO() {
        const now = new Date();
        const year = now.getFullYear();
        const month = String(now.getMonth() + 1).padStart(2, "0");
        const day = String(now.getDate()).padStart(2, "0");
        return `${year}-${month}-${day}`;
    }

    function formatDate(isoDate) {
        if (!isoDate) return "";
        const parsed = new Date(`${isoDate}T00:00:00`);
        if (Number.isNaN(parsed.getTime())) return isoDate;
        return new Intl.DateTimeFormat("en-IN", {
            day: "2-digit",
            month: "short",
            year: "numeric"
        }).format(parsed);
    }

    function toPaise(value) {
        const num = Number(value);
        if (!Number.isFinite(num)) return NaN;
        return Math.round(num * 100);
    }

    function toBasisPoints(percentValue) {
        const num = Number(percentValue);
        if (!Number.isFinite(num)) return NaN;
        return Math.round(num * 100);
    }

    function formatMoney(paise, currency = "INR") {
        const amount = (Number(paise) || 0) / 100;
        try {
            return new Intl.NumberFormat("en-IN", {
                style: "currency",
                currency: currency || "INR",
                minimumFractionDigits: 2,
                maximumFractionDigits: 2
            }).format(amount);
        } catch {
            return `₹${amount.toFixed(2)}`;
        }
    }

    function formatSignedMoney(paise, currency = "INR") {
        if (paise > 0) return `+${formatMoney(paise, currency)}`;
        if (paise < 0) return `-${formatMoney(Math.abs(paise), currency)}`;
        return formatMoney(0, currency);
    }

    function getInitials(name) {
        const parts = String(name || "User")
            .trim()
            .split(/\s+/)
            .filter(Boolean);
        if (parts.length === 0) return "RS";
        if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
        return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
    }

    function isValidEmail(email) {
        return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(email || "").trim());
    }

    // -----------------------------------------------------------------------
    // Splitting & Debt Math (Integer Paise)
    // -----------------------------------------------------------------------
    function computeEqualShares(amountPaise, participantIds) {
        const count = participantIds.length;
        const shares = {};
        if (count === 0) return shares;
        const base = Math.floor(amountPaise / count);
        const remainder = amountPaise % count;
        participantIds.forEach((id, index) => {
            shares[id] = base + (index < remainder ? 1 : 0);
        });
        return shares;
    }

    function computePercentageShares(amountPaise, participantEntries) {
        // participantEntries: [{ id, bps }] where sum(bps) === 10000
        const shares = {};
        const raw = participantEntries.map(entry => {
            const exact = (amountPaise * entry.bps) / 10000;
            const floored = Math.floor(exact);
            return {
                id: entry.id,
                floored,
                frac: exact - floored
            };
        });

        let allocated = raw.reduce((sum, item) => sum + item.floored, 0);
        let remainder = amountPaise - allocated;

        const sortedForRemainder = [...raw].sort((a, b) => b.frac - a.frac);
        for (let i = 0; i < sortedForRemainder.length && remainder > 0; i += 1) {
            sortedForRemainder[i].floored += 1;
            remainder -= 1;
        }

        raw.forEach(item => {
            shares[item.id] = item.floored;
        });
        return shares;
    }

    function simplifyDebts(netBalancesById, nameLookup) {
        const creditors = [];
        const debtors = [];

        Object.entries(netBalancesById).forEach(([id, netPaise]) => {
            if (netPaise > 0) {
                creditors.push({ id, amountPaise: netPaise });
            } else if (netPaise < 0) {
                debtors.push({ id, amountPaise: -netPaise });
            }
        });

        creditors.sort((a, b) => b.amountPaise - a.amountPaise || a.id.localeCompare(b.id));
        debtors.sort((a, b) => b.amountPaise - a.amountPaise || a.id.localeCompare(b.id));

        const transfers = [];
        let i = 0;
        let j = 0;

        while (i < debtors.length && j < creditors.length) {
            const debtor = debtors[i];
            const creditor = creditors[j];
            const transferPaise = Math.min(debtor.amountPaise, creditor.amountPaise);

            if (transferPaise > 0) {
                transfers.push({
                    fromId: debtor.id,
                    fromName: nameLookup[debtor.id] || debtor.id,
                    toId: creditor.id,
                    toName: nameLookup[creditor.id] || creditor.id,
                    amountPaise: transferPaise
                });
            }

            debtor.amountPaise -= transferPaise;
            creditor.amountPaise -= transferPaise;

            if (debtor.amountPaise === 0) i += 1;
            if (creditor.amountPaise === 0) j += 1;
        }

        return transfers;
    }

    // -----------------------------------------------------------------------
    // Backend REST API Client (fetch() with httpOnly JWT cookies)
    // -----------------------------------------------------------------------
    function buildMemberKey(email) {
        return String(email || "").trim().toLowerCase();
    }

    function getUserIdentityKey(user) {
        return buildMemberKey(user?.email);
    }

    function redirectToLogin() {
        currentSnapshot = null;
        pendingMembers = [];
        if (window.location.hash !== "#login" && window.location.hash !== "#register") {
            window.location.hash = "#login";
        } else if (typeof showAuthView === "function") {
            showAuthView(window.location.hash === "#register" ? "register" : "login", { moveFocus: true });
        }
    }

    async function apiRequest(path, { method = "GET", body, handle401 = true } = {}) {
        const headers = {};
        const options = {
            method,
            credentials: "include",
            headers
        };

        if (body !== undefined) {
            headers["Content-Type"] = "application/json";
            options.body = JSON.stringify(body);
        }

        let response;
        try {
            response = await fetch(`${API_BASE}${path}`, options);
        } catch {
            showToast(`Cannot reach the server at ${API_BASE}. Make sure the backend is running.`, "error");
            const err = new Error(`Cannot reach the server at ${API_BASE}.`);
            err.isNetworkError = true;
            throw err;
        }

        let data = null;
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
            try {
                data = await response.json();
            } catch {
                data = null;
            }
        }

        if (response.status === 401 && handle401) {
            redirectToLogin();
            const err = new Error(data?.error?.message || "Please sign in again.");
            err.status = 401;
            err.code = data?.error?.code || "unauthorized";
            err.fields = data?.error?.fields || {};
            throw err;
        }

        if (!response.ok) {
            const err = new Error(data?.error?.message || `Request failed (${response.status}).`);
            err.status = response.status;
            err.code = data?.error?.code || "api_error";
            err.fields = data?.error?.fields || {};
            throw err;
        }

        return data;
    }

    const api = {
        async getSession() {
            try {
                const data = await apiRequest("/auth/me", { handle401: false });
                return data?.user || null;
            } catch {
                return null;
            }
        },

        async register({ fullName, email, password }) {
            const data = await apiRequest("/auth/register", {
                method: "POST",
                body: { fullName, email, password },
                handle401: false
            });
            return data.user;
        },

        async login({ email, password }) {
            const data = await apiRequest("/auth/login", {
                method: "POST",
                body: { email, password },
                handle401: false
            });
            return data.user;
        },

        async logout() {
            try {
                await apiRequest("/auth/logout", { method: "POST", handle401: false });
            } catch {
                // Always clear client session state even if server is unreachable.
            }
        },

        async updateProfile({ name, email, currency, notifyNewExpense, notifySettlement }) {
            return await apiRequest("/profile", {
                method: "PUT",
                body: { name, email, currency, notifyNewExpense, notifySettlement }
            });
        },

        async getAppSnapshot() {
            const [meData, summary, groups, notifications] = await Promise.all([
                apiRequest("/auth/me"),
                apiRequest("/balances/summary"),
                apiRequest("/groups"),
                apiRequest("/notifications")
            ]);

            const user = meData?.user;
            if (!user) return null;

            const perGroupResults = await Promise.all(
                groups.map(async group => {
                    const [expRes, settlements] = await Promise.all([
                        apiRequest(`/groups/${encodeURIComponent(group.id)}/expenses?perPage=100`),
                        apiRequest(`/groups/${encodeURIComponent(group.id)}/settlements`)
                    ]);
                    return {
                        group,
                        expenses: Array.isArray(expRes?.items) ? expRes.items : [],
                        settlements: Array.isArray(settlements) ? settlements : []
                    };
                })
            );

            const userKey = getUserIdentityKey(user);
            const memberNameByKey = { [userKey]: user.name };
            const summaryByGroupId = {};
            (summary.groups || []).forEach(g => {
                summaryByGroupId[g.groupId] = g;
            });

            const groupStats = {};
            const allExpenses = [];
            const allSettlements = [];

            perGroupResults.forEach(({ group, expenses, settlements }) => {
                group.members.forEach(member => {
                    memberNameByKey[buildMemberKey(member.email)] = member.name;
                });

                const gs = summaryByGroupId[group.id] || {};
                groupStats[group.id] = {
                    group,
                    totalExpensesPaise: gs.totalExpensesPaise || 0,
                    expenses,
                    settlements,
                    netByMember: gs.netByMember || {},
                    userNetPaise: gs.userNetPaise || 0,
                    pendingTransfers: gs.pendingTransfers || []
                };

                allExpenses.push(...expenses);
                allSettlements.push(...settlements);
            });

            allExpenses.sort((a, b) => (b.date || "").localeCompare(a.date || "") || (b.createdAt || "").localeCompare(a.createdAt || ""));
            allSettlements.sort((a, b) => (b.date || "").localeCompare(a.date || "") || (b.createdAt || "").localeCompare(a.createdAt || ""));

            return {
                user,
                computed: {
                    userKey,
                    memberNameByKey,
                    userGroups: groups,
                    groupStats,
                    individualBalances: summary.individualBalances || [],
                    totalOwedToYouPaise: summary.totalOwedToYouPaise || 0,
                    totalYouOwePaise: summary.totalYouOwePaise || 0,
                    netBalancePaise: summary.netBalancePaise || 0,
                    totalAllGroupExpensesPaise: summary.totalAllGroupExpensesPaise || 0,
                    pendingTransactions: summary.pendingTransactions || [],
                    optimizedPlan: summary.optimizedPlan || []
                },
                expenses: allExpenses,
                settlements: allSettlements,
                notifications: Array.isArray(notifications) ? notifications : []
            };
        },

        async createGroup({ name, category, description, members }) {
            return await apiRequest("/groups", {
                method: "POST",
                body: { name, category, description, members }
            });
        },

        async createExpense({ title, amountPaise, groupId, paidByKey, date, description, splitMethod, shares }) {
            return await apiRequest(`/groups/${encodeURIComponent(groupId)}/expenses`, {
                method: "POST",
                body: {
                    title,
                    amountPaise,
                    paidByKey,
                    date,
                    description,
                    splitMethod,
                    shares
                }
            });
        },

        async deleteExpense(expenseId) {
            return await apiRequest(`/expenses/${encodeURIComponent(expenseId)}`, {
                method: "DELETE"
            });
        },

        async createSettlement({ fromKey, toKey, amountPaise, groupId = null }) {
            if (groupId) {
                const created = await apiRequest(`/groups/${encodeURIComponent(groupId)}/settlements`, {
                    method: "POST",
                    body: { fromKey, toKey, amountPaise }
                });
                return [created];
            }

            const [summary, groups] = await Promise.all([
                apiRequest("/balances/summary"),
                apiRequest("/groups")
            ]);
            const summaryByGroupId = {};
            (summary.groups || []).forEach(g => {
                summaryByGroupId[g.groupId] = g;
            });

            let remaining = amountPaise;
            const created = [];
            const sharedGroups = groups.filter(
                g =>
                    g.members.some(m => buildMemberKey(m.email) === buildMemberKey(fromKey)) &&
                    g.members.some(m => buildMemberKey(m.email) === buildMemberKey(toKey))
            );

            for (const g of sharedGroups) {
                if (remaining <= 0) break;
                const netMap = summaryByGroupId[g.id]?.netByMember || {};
                const fromNet = netMap[buildMemberKey(fromKey)] || 0;
                const toNet = netMap[buildMemberKey(toKey)] || 0;
                if (fromNet < 0 && toNet > 0) {
                    const alloc = Math.min(remaining, -fromNet, toNet);
                    if (alloc > 0) {
                        const s = await apiRequest(`/groups/${encodeURIComponent(g.id)}/settlements`, {
                            method: "POST",
                            body: { fromKey, toKey, amountPaise: alloc }
                        });
                        created.push(s);
                        remaining -= alloc;
                    }
                }
            }

            if (created.length === 0) {
                throw new Error("No matching group balance found for this settlement.");
            }

            return created;
        },

        async markAllNotificationsRead() {
            return await apiRequest("/notifications/read-all", {
                method: "POST"
            });
        },

        async loadSampleData() {
            throw new Error("Sample data is unavailable with the live backend. Create an account and add a group instead.");
        }
    };

    // -----------------------------------------------------------------------
    // UI State & DOM References
    // -----------------------------------------------------------------------
    const CATEGORY_LABELS = {
        hostel: "Hostel",
        trip: "Trip",
        roommates: "Roommates",
        other: "Other"
    };

    const SPLIT_LABELS = {
        equal: "Equal",
        exact: "Exact",
        percentage: "Percentage"
    };

    let currentSnapshot = null;
    let pendingMembers = [];
    let activeGroupId = null;

    const authSection = document.querySelector("#auth-section");
    const appShell = document.querySelector("#app-shell");
    const loginSection = document.querySelector("#login-section");
    const registerSection = document.querySelector("#register-section");
    const forgotPasswordSection = document.querySelector("#forgot-password-section");
    const resetPasswordSection = document.querySelector("#reset-password-section");
    const loginForm = document.querySelector("#login-form");
    const registerForm = document.querySelector("#register-form");
    const forgotPasswordForm = document.querySelector("#forgot-password-form");
    const resetPasswordForm = document.querySelector("#reset-password-form");
    let pendingResetToken = "";
    const pageTitle = document.querySelector("#page-title");
    const navLinks = document.querySelectorAll(".nav-link");
    const pageSections = document.querySelectorAll(".page-section");

    const toastContainer = document.querySelector("#toast-container");
    const confirmModal = document.querySelector("#confirm-modal");
    const modalTitle = document.querySelector("#modal-title");
    const modalMessage = document.querySelector("#modal-message");
    const modalAmountGroup = document.querySelector("#modal-amount-group");
    const modalCurrencySymbol = document.querySelector("#modal-currency-symbol");
    const modalSettleAmount = document.querySelector("#modal-settle-amount");
    const modalAmountError = document.querySelector("#modal-amount-error");
    const modalConfirmBtn = document.querySelector("#modal-confirm-btn");
    const modalCancelBtn = document.querySelector("#modal-cancel-btn");
    const modalCloseBtn = document.querySelector("#modal-close-btn");

    const notificationsBtn = document.querySelector("#notifications-btn");
    const notificationsDropdown = document.querySelector("#notifications-dropdown");
    const notificationBadge = document.querySelector("#notification-badge");
    const notificationsList = document.querySelector("#notifications-list");
    const notificationsEmpty = document.querySelector("#notifications-empty");

    const globalSearchInput = document.querySelector("#global-search-input");
    const searchResultsSection = document.querySelector("#search-results-section");
    const searchResultsContent = document.querySelector("#search-results-content");

    const groupDetailsSection = document.querySelector("#group-details-section");
    const editGroupBtn = document.querySelector("#edit-group-btn");
    const editGroupModal = document.querySelector("#edit-group-modal");
    const editGroupCloseBtn = document.querySelector("#edit-group-close-btn");
    const editGroupCancelBtn = document.querySelector("#edit-group-cancel-btn");
    const editGroupForm = document.querySelector("#edit-group-form");
    const editGroupNameInput = document.querySelector("#edit-group-name-input");
    const editGroupDescInput = document.querySelector("#edit-group-description-input");
    const editGroupError = document.querySelector("#edit-group-error");
    const editGroupNameError = document.querySelector("#edit-group-name-error");
    const editGroupMembersList = document.querySelector("#edit-group-members-list");
    const editGroupMemberError = document.querySelector("#edit-group-member-error");
    const editGroupAddMemberForm = document.querySelector("#edit-group-add-member-form");
    const editMemberNameInput = document.querySelector("#edit-member-name-input");
    const editMemberEmailInput = document.querySelector("#edit-member-email-input");
    const expenseGroupSelect = document.querySelector("#expense-group-select");
    const expensePaidBySelect = document.querySelector("#expense-paid-by-select");
    const expenseParticipantsList = document.querySelector("#expense-participants-list");
    const expenseDateInput = document.querySelector("#expense-date-input");
    const expenseAmountInput = document.querySelector("#expense-amount-input");

    // -----------------------------------------------------------------------
    // Toast, Inline Validation & Accessible Confirm Modal
    // -----------------------------------------------------------------------
    function showToast(message, type = "info") {
        if (!toastContainer) return;
        const toast = document.createElement("div");
        toast.className = `toast toast--${type}`;
        toast.textContent = message;
        toastContainer.appendChild(toast);

        window.setTimeout(() => {
            toast.remove();
        }, 3600);
    }

    function setFieldError(inputEl, errorEl, message) {
        if (inputEl) inputEl.setAttribute("aria-invalid", "true");
        if (errorEl) {
            errorEl.textContent = message;
            errorEl.hidden = false;
        }
    }

    function clearFieldError(inputEl, errorEl) {
        if (inputEl) inputEl.removeAttribute("aria-invalid");
        if (errorEl) {
            errorEl.textContent = "";
            errorEl.hidden = true;
        }
    }

    function clearFormErrors(form) {
        if (!form) return;
        form.querySelectorAll("[aria-invalid='true']").forEach(el => {
            el.removeAttribute("aria-invalid");
        });
        form.querySelectorAll(".field-error").forEach(el => {
            el.textContent = "";
            el.hidden = true;
        });
    }

    function setFormBannerError(bannerEl, message) {
        if (!bannerEl) return;
        if (!message) {
            bannerEl.textContent = "";
            bannerEl.hidden = true;
        } else {
            bannerEl.textContent = message;
            bannerEl.hidden = false;
        }
    }

    let modalResolver = null;
    let lastFocusedBeforeModal = null;
    let modalConfig = {};

    function closeModal(result) {
        if (!confirmModal || confirmModal.hidden) return;
        confirmModal.hidden = true;
        clearFieldError(modalSettleAmount, modalAmountError);
        const resolve = modalResolver;
        modalResolver = null;
        if (lastFocusedBeforeModal && typeof lastFocusedBeforeModal.focus === "function") {
            lastFocusedBeforeModal.focus();
        }
        lastFocusedBeforeModal = null;
        if (resolve) resolve(result);
    }

    function openConfirmModal({
        title,
        message,
        confirmText = "Confirm",
        danger = false,
        allowAmount = false,
        maxPaise = 0,
        defaultPaise = 0,
        currency = "INR"
    }) {
        return new Promise(resolve => {
            lastFocusedBeforeModal = document.activeElement;
            modalResolver = resolve;
            modalConfig = { allowAmount, maxPaise, currency };

            modalTitle.textContent = title;
            modalMessage.textContent = message;
            modalConfirmBtn.textContent = confirmText;
            modalConfirmBtn.className = danger ? "btn btn-danger" : "btn btn-primary";

            clearFieldError(modalSettleAmount, modalAmountError);

            if (allowAmount) {
                modalAmountGroup.hidden = false;
                modalCurrencySymbol.textContent = CURRENCY_SYMBOLS[currency] || "₹";
                modalSettleAmount.max = (maxPaise / 100).toFixed(2);
                modalSettleAmount.value = (defaultPaise / 100).toFixed(2);
            } else {
                modalAmountGroup.hidden = true;
                modalSettleAmount.value = "";
            }

            confirmModal.hidden = false;
            if (allowAmount) {
                modalSettleAmount.focus();
                modalSettleAmount.select();
            } else {
                modalConfirmBtn.focus();
            }
        });
    }

    modalConfirmBtn?.addEventListener("click", () => {
        if (modalConfig.allowAmount) {
            const amountPaise = toPaise(modalSettleAmount.value);
            if (!Number.isFinite(amountPaise) || amountPaise <= 0) {
                setFieldError(
                    modalSettleAmount,
                    modalAmountError,
                    "Please enter an amount greater than 0."
                );
                modalSettleAmount.focus();
                return;
            }
            if (amountPaise > modalConfig.maxPaise) {
                setFieldError(
                    modalSettleAmount,
                    modalAmountError,
                    `Amount cannot exceed ${formatMoney(modalConfig.maxPaise, modalConfig.currency)}.`
                );
                modalSettleAmount.focus();
                return;
            }
            closeModal({ confirmed: true, amountPaise });
            return;
        }
        closeModal({ confirmed: true });
    });

    modalCancelBtn?.addEventListener("click", () => closeModal({ confirmed: false }));
    modalCloseBtn?.addEventListener("click", () => closeModal({ confirmed: false }));

    confirmModal?.addEventListener("click", event => {
        if (event.target === confirmModal) {
            closeModal({ confirmed: false });
        }
    });

    document.addEventListener("keydown", event => {
        if (!confirmModal || confirmModal.hidden) return;
        if (event.key === "Escape") {
            event.preventDefault();
            closeModal({ confirmed: false });
            return;
        }
        if (event.key === "Tab") {
            const focusables = [...confirmModal.querySelectorAll("button, input, [href], select, textarea")]
                .filter(el => !el.hidden && !el.disabled && el.offsetParent !== null);
            if (focusables.length === 0) return;
            const first = focusables[0];
            const last = focusables[focusables.length - 1];
            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    // -----------------------------------------------------------------------
    // Password Show/Hide Toggles
    // -----------------------------------------------------------------------
    document.querySelectorAll(".password-toggle-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            const input = document.getElementById(btn.dataset.target);
            if (!input) return;
            const showing = input.type === "text";
            input.type = showing ? "password" : "text";
            btn.textContent = showing ? "Show" : "Hide";
            btn.setAttribute("aria-pressed", String(!showing));
            btn.setAttribute("aria-label", showing ? "Show password" : "Hide password");
        });
    });

    // -----------------------------------------------------------------------
    // Hash Routing & View Switching (using `hidden` attribute only)
    // -----------------------------------------------------------------------
    const ROUTE_CONFIG = {
        dashboard: { sectionId: "dashboard-section", title: "Dashboard", navRoute: "dashboard" },
        groups: { sectionId: "groups-section", title: "My Groups", navRoute: "groups" },
        expenses: { sectionId: "expenses-section", title: "All Expenses", navRoute: "expenses" },
        balances: { sectionId: "balances-section", title: "Balances", navRoute: "balances" },
        "settle-up": { sectionId: "settle-up-section", title: "Settle Up", navRoute: "settle-up" },
        profile: { sectionId: "profile-section", title: "Profile", navRoute: "profile" }
    };

    function parseHash(rawHash) {
        const clean = String(rawHash || "").replace(/^#/, "").trim();
        const [pathPart, queryPart] = clean.split("?");
        if (!pathPart || pathPart === "login" || pathPart === "login-section") {
            return { type: "auth", route: "login" };
        }
        if (pathPart === "register" || pathPart === "register-section") {
            return { type: "auth", route: "register" };
        }
        if (pathPart === "forgot-password") {
            return { type: "auth", route: "forgot-password" };
        }
        if (pathPart === "reset-password") {
            const params = new URLSearchParams(queryPart || "");
            return { type: "auth", route: "reset-password", token: params.get("token") || "" };
        }
        if (pathPart.startsWith("group/")) {
            return { type: "group-detail", groupId: pathPart.slice("group/".length) };
        }
        const aliases = {
            "dashboard-section": "dashboard",
            "groups-section": "groups",
            "expenses-section": "expenses",
            "balances-section": "balances",
            "settle-up-section": "settle-up",
            "profile-section": "profile"
        };
        const normalized = aliases[pathPart] || pathPart;
        if (ROUTE_CONFIG[normalized]) {
            return { type: "app", route: normalized };
        }
        return { type: "app", route: "dashboard" };
    }

    function showAuthView(route = "login", { moveFocus = true, token = "" } = {}) {
        appShell.hidden = true;
        authSection.hidden = false;
        authSection.classList.add("auth-container--single");

        const isRegister = route === "register";
        const isForgot = route === "forgot-password";
        const isReset = route === "reset-password";
        const isLogin = !isRegister && !isForgot && !isReset;

        loginSection.hidden = !isLogin;
        registerSection.hidden = !isRegister;
        if (forgotPasswordSection) forgotPasswordSection.hidden = !isForgot;
        if (resetPasswordSection) resetPasswordSection.hidden = !isReset;

        if (isReset) {
            pendingResetToken = token || "";
            const errEl = document.querySelector("#reset-password-error");
            const okEl = document.querySelector("#reset-password-success");
            if (okEl) {
                okEl.hidden = true;
                okEl.textContent = "";
            }
            if (!pendingResetToken) {
                setFormBannerError(errEl, "Missing reset token. Please request a new reset link.");
            } else {
                setFormBannerError(errEl, "");
            }
            document.title = "Reset Password — RoomSplit";
        } else if (isForgot) {
            const errEl = document.querySelector("#forgot-password-error");
            const okEl = document.querySelector("#forgot-password-success");
            setFormBannerError(errEl, "");
            if (okEl) {
                okEl.hidden = true;
                okEl.textContent = "";
            }
            document.title = "Forgot Password — RoomSplit";
        } else if (isRegister) {
            document.title = "Create Account — RoomSplit";
        } else {
            document.title = "Login — RoomSplit";
        }

        if (moveFocus) {
            const activeCard = isRegister
                ? registerSection
                : isForgot
                    ? forgotPasswordSection
                    : isReset
                        ? resetPasswordSection
                        : loginSection;
            activeCard?.querySelector("h2")?.focus({ preventScroll: true });
        }
    }

    function showAppRoute(parsedRoute, { moveFocus = true } = {}) {
        authSection.hidden = true;
        appShell.hidden = false;

        pageSections.forEach(section => {
            section.hidden = true;
        });

        let config = ROUTE_CONFIG.dashboard;
        if (parsedRoute.type === "group-detail") {
            config = ROUTE_CONFIG.groups;
            activeGroupId = parsedRoute.groupId;
        } else {
            config = ROUTE_CONFIG[parsedRoute.route] || ROUTE_CONFIG.dashboard;
            activeGroupId = null;
        }

        const targetSection = document.getElementById(config.sectionId);
        if (targetSection) {
            targetSection.hidden = false;
        }

        if (parsedRoute.type === "group-detail" && currentSnapshot) {
            renderGroupDetails(parsedRoute.groupId);
        } else if (groupDetailsSection) {
            groupDetailsSection.hidden = true;
        }

        navLinks.forEach(link => {
            if (link.dataset.route === config.navRoute) {
                link.setAttribute("aria-current", "page");
            } else {
                link.removeAttribute("aria-current");
            }
        });

        if (pageTitle) {
            pageTitle.textContent = config.title;
        }
        document.title = `${config.title} — RoomSplit`;

        if (moveFocus) {
            if (parsedRoute.type === "group-detail" && groupDetailsSection && !groupDetailsSection.hidden) {
                groupDetailsSection.querySelector("#group-details-heading")?.focus({ preventScroll: true });
                groupDetailsSection.scrollIntoView({ behavior: "smooth", block: "start" });
            } else {
                targetSection?.querySelector("h2")?.focus({ preventScroll: true });
                window.scrollTo({ top: 0, behavior: "smooth" });
            }
        }
    }

    async function handleRouteChange({ moveFocus = true } = {}) {
        const parsed = parseHash(window.location.hash);
        const sessionUser = await api.getSession();

        if (!sessionUser) {
            currentSnapshot = null;
            if (parsed.type !== "auth") {
                if (window.location.hash !== "#login") {
                    window.location.hash = "#login";
                    return;
                }
            }
            showAuthView(parsed.route, { moveFocus, token: parsed.token || "" });
            return;
        }

        if (parsed.type === "auth") {
            window.location.hash = "#dashboard";
            return;
        }

        await refreshSnapshot();
        showAppRoute(parsed, { moveFocus });
    }

    function navigateTo(hash) {
        if (window.location.hash === hash) {
            handleRouteChange({ moveFocus: true });
        } else {
            window.location.hash = hash;
        }
    }

    window.addEventListener("hashchange", () => {
        handleRouteChange({ moveFocus: true });
    });

    // Sidebar logout click
    document.querySelector(".nav-link-logout")?.addEventListener("click", async event => {
        event.preventDefault();
        await api.logout();
        pendingMembers = [];
        globalSearchInput.value = "";
        searchResultsSection.hidden = true;
        notificationsDropdown.hidden = true;
        showToast("You have been logged out.", "info");
        navigateTo("#login");
    });

    document.querySelector("#profile-logout-btn")?.addEventListener("click", async () => {
        await api.logout();
        pendingMembers = [];
        globalSearchInput.value = "";
        searchResultsSection.hidden = true;
        notificationsDropdown.hidden = true;
        showToast("You have been logged out.", "info");
        navigateTo("#login");
    });

    // Quick actions
    document.querySelector("#quick-create-group-btn")?.addEventListener("click", () => {
        navigateTo("#groups");
    });
    document.querySelector("#quick-add-expense-btn")?.addEventListener("click", () => {
        navigateTo("#expenses");
    });
    document.querySelector("#quick-settle-up-btn")?.addEventListener("click", () => {
        navigateTo("#settle-up");
    });

    document.querySelector("#close-group-details-btn")?.addEventListener("click", () => {
        navigateTo("#groups");
    });

    function closeEditGroupModal() {
        if (!editGroupModal) return;
        editGroupModal.hidden = true;
        setFormBannerError(editGroupError, "");
        setFormBannerError(editGroupMemberError, "");
        setFieldError(editGroupNameError, editGroupNameInput, "");
    }

    function renderEditGroupMembers(group) {
        if (!editGroupMembersList || !group) return;
        const rows = group.members.map(m => {
            const li = document.createElement("li");
            li.style.display = "flex";
            li.style.alignItems = "center";
            li.style.justifyContent = "space-between";
            li.style.gap = "0.75rem";

            const label = document.createElement("span");
            label.textContent = `${m.name} (${m.email})`;
            li.appendChild(label);

            if (m.userId && m.userId === group.createdBy) {
                const badge = document.createElement("span");
                badge.className = "badge category-badge";
                badge.textContent = "Creator";
                li.appendChild(badge);
            } else {
                const removeBtn = document.createElement("button");
                removeBtn.type = "button";
                removeBtn.className = "btn btn-outline btn-small";
                removeBtn.textContent = "Remove";
                removeBtn.addEventListener("click", async () => {
                    setFormBannerError(editGroupMemberError, "");
                    removeBtn.disabled = true;
                    try {
                        await apiRequest(`/groups/${encodeURIComponent(group.id)}/members/${encodeURIComponent(m.id)}`, {
                            method: "DELETE"
                        });
                        showToast(`Removed ${m.name} from the group.`, "success");
                        await refreshSnapshot();
                        const updated = currentSnapshot?.computed.groupStats[group.id]?.group;
                        if (updated) {
                            renderEditGroupMembers(updated);
                        }
                    } catch (err) {
                        setFormBannerError(editGroupMemberError, err.message || "Could not remove member.");
                        removeBtn.disabled = false;
                    }
                });
                li.appendChild(removeBtn);
            }
            return li;
        });
        editGroupMembersList.replaceChildren(...rows);
    }

    function openEditGroupModal(groupId) {
        const stats = currentSnapshot?.computed.groupStats[groupId];
        if (!stats || !editGroupModal) return;
        const { group } = stats;
        if (group.createdBy !== currentSnapshot.user.id) {
            showToast("Only the group creator can edit this group.", "error");
            return;
        }
        editGroupModal.dataset.groupId = group.id;
        editGroupNameInput.value = group.name || "";
        editGroupDescInput.value = group.description || "";
        editMemberNameInput.value = "";
        editMemberEmailInput.value = "";
        setFormBannerError(editGroupError, "");
        setFormBannerError(editGroupMemberError, "");
        setFieldError(editGroupNameError, editGroupNameInput, "");
        renderEditGroupMembers(group);
        editGroupModal.hidden = false;
        editGroupNameInput.focus({ preventScroll: true });
    }

    editGroupBtn?.addEventListener("click", () => {
        if (activeGroupId) openEditGroupModal(activeGroupId);
    });
    editGroupCloseBtn?.addEventListener("click", closeEditGroupModal);
    editGroupCancelBtn?.addEventListener("click", closeEditGroupModal);
    editGroupModal?.addEventListener("click", event => {
        if (event.target === editGroupModal) closeEditGroupModal();
    });

    editGroupForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const groupId = editGroupModal?.dataset.groupId;
        if (!groupId) return;

        const name = editGroupNameInput.value.trim();
        const description = editGroupDescInput.value.trim();
        setFormBannerError(editGroupError, "");
        setFieldError(editGroupNameError, editGroupNameInput, "");

        if (name.length < 2) {
            setFieldError(editGroupNameError, editGroupNameInput, "Group name must be at least 2 characters.");
            return;
        }

        const saveBtn = document.querySelector("#edit-group-save-btn");
        if (saveBtn) saveBtn.disabled = true;
        try {
            await apiRequest(`/groups/${encodeURIComponent(groupId)}`, {
                method: "PUT",
                body: { name, description }
            });
            showToast("Group updated.", "success");
            await refreshSnapshot();
            const updated = currentSnapshot?.computed.groupStats[groupId]?.group;
            if (updated) {
                renderEditGroupMembers(updated);
            }
        } catch (err) {
            setFormBannerError(editGroupError, err.message || "Could not update group.");
        } finally {
            if (saveBtn) saveBtn.disabled = false;
        }
    });

    editGroupAddMemberForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const groupId = editGroupModal?.dataset.groupId;
        if (!groupId) return;

        const name = editMemberNameInput.value.trim();
        const email = editMemberEmailInput.value.trim().toLowerCase();
        setFormBannerError(editGroupMemberError, "");

        if (!name || !email) {
            setFormBannerError(editGroupMemberError, "Enter both member name and email.");
            return;
        }

        const addBtn = document.querySelector("#edit-add-member-btn");
        if (addBtn) addBtn.disabled = true;
        try {
            await apiRequest(`/groups/${encodeURIComponent(groupId)}/members`, {
                method: "POST",
                body: { name, email }
            });
            editMemberNameInput.value = "";
            editMemberEmailInput.value = "";
            showToast(`Added ${name} to the group.`, "success");
            await refreshSnapshot();
            const updated = currentSnapshot?.computed.groupStats[groupId]?.group;
            if (updated) {
                renderEditGroupMembers(updated);
            }
        } catch (err) {
            setFormBannerError(editGroupMemberError, err.message || "Could not add member.");
        } finally {
            if (addBtn) addBtn.disabled = false;
        }
    });

    // -----------------------------------------------------------------------
    // Render All Views From State (Safe DOM / textContent Only)
    // -----------------------------------------------------------------------
    function buildBalanceCell(paise, currency, textPrefix = "") {
        const td = document.createElement("td");
        if (paise > 0) {
            td.className = "balance-positive";
            td.textContent = `${textPrefix}${formatSignedMoney(paise, currency)}`;
        } else if (paise < 0) {
            td.className = "balance-negative";
            td.textContent = `${textPrefix}${formatSignedMoney(paise, currency)}`;
        } else {
            td.className = "balance-zero";
            td.textContent = formatMoney(0, currency);
        }
        return td;
    }

    function renderHeaderAndProfile() {
        const { user } = currentSnapshot;
        const initials = getInitials(user.name);

        document.querySelector("#header-avatar-initials").textContent = initials;
        document.querySelector("#header-user-name").textContent = user.name;
        document.querySelector("#profile-avatar-initials").textContent = initials;
        document.querySelector("#profile-details-heading").textContent = user.name;
        document.querySelector("#profile-email").textContent = user.email;

        document.querySelector("#settings-display-name").value = user.name;
        document.querySelector("#settings-email").value = user.email;
        document.querySelector("#settings-currency").value = user.currency || "INR";
        document.querySelector("#notify-new-expense").checked = Boolean(user.notifyNewExpense);
        document.querySelector("#notify-settlement").checked = Boolean(user.notifySettlement);

        const symbol = CURRENCY_SYMBOLS[user.currency] || "₹";
        const expSym = document.querySelector("#expense-currency-symbol");
        if (expSym) expSym.textContent = symbol;
    }

    function renderNotifications() {
        const { notifications } = currentSnapshot;
        const unreadCount = notifications.filter(n => !n.read).length;

        if (unreadCount > 0) {
            notificationBadge.textContent = String(unreadCount);
            notificationBadge.setAttribute("aria-label", `${unreadCount} unread notifications`);
            notificationBadge.hidden = false;
        } else {
            notificationBadge.textContent = "0";
            notificationBadge.hidden = true;
        }

        if (notifications.length === 0) {
            notificationsList.replaceChildren();
            notificationsEmpty.hidden = false;
            return;
        }

        notificationsEmpty.hidden = true;
        const items = notifications.slice(0, 10).map(note => {
            const li = document.createElement("li");
            li.className = note.read ? "notification-item" : "notification-item notification-item--unread";
            const msg = document.createElement("span");
            msg.textContent = note.message;
            const time = document.createElement("time");
            time.className = "notification-time";
            time.dateTime = note.date;
            time.textContent = formatDate(note.date);
            li.append(msg, time);
            return li;
        });
        notificationsList.replaceChildren(...items);
    }

    function renderDashboard() {
        const { user, computed, expenses, settlements } = currentSnapshot;
        const currency = user.currency || "INR";

        document.querySelector("#summary-total-expenses").textContent = formatMoney(
            computed.totalAllGroupExpensesPaise,
            currency
        );
        document.querySelector("#summary-you-owe").textContent = formatMoney(
            computed.totalYouOwePaise,
            currency
        );
        document.querySelector("#summary-you-are-owed").textContent = formatMoney(
            computed.totalOwedToYouPaise,
            currency
        );
        document.querySelector("#summary-active-groups").textContent = String(computed.userGroups.length);

        const recentExpensesTbody = document.querySelector("#recent-expenses-tbody");
        const recentExpensesEmpty = document.querySelector("#recent-expenses-empty");
        const recentExpensesTable = document.querySelector("#recent-expenses-table");

        const topExpenses = expenses.slice(0, 5);
        if (topExpenses.length === 0) {
            recentExpensesTbody.replaceChildren();
            recentExpensesEmpty.hidden = false;
            recentExpensesTable.hidden = true;
        } else {
            recentExpensesEmpty.hidden = true;
            recentExpensesTable.hidden = false;

            const rows = topExpenses.map(exp => {
                const tr = document.createElement("tr");
                const groupName = computed.groupStats[exp.groupId]?.group.name || "Group";
                const payerName = computed.memberNameByKey[exp.paidByKey] || exp.paidByKey;

                const tdTitle = document.createElement("td");
                tdTitle.textContent = exp.title;
                const tdGroup = document.createElement("td");
                tdGroup.textContent = groupName;
                const tdPayer = document.createElement("td");
                tdPayer.textContent = payerName;
                const tdDate = document.createElement("td");
                const timeEl = document.createElement("time");
                timeEl.dateTime = exp.date;
                timeEl.textContent = formatDate(exp.date);
                tdDate.appendChild(timeEl);
                const tdAmt = document.createElement("td");
                tdAmt.textContent = formatMoney(exp.amountPaise, currency);

                tr.append(tdTitle, tdGroup, tdPayer, tdDate, tdAmt);
                return tr;
            });
            recentExpensesTbody.replaceChildren(...rows);
        }

        // Recent Activity (combined expenses + settlements sorted by createdAt desc)
        const activityList = document.querySelector("#recent-activity-list");
        const activityEmpty = document.querySelector("#recent-activity-empty");

        const combined = [
            ...expenses.map(exp => ({
                type: "expense",
                date: exp.date,
                createdAt: exp.createdAt,
                actor: computed.memberNameByKey[exp.paidByKey] || exp.paidByKey,
                title: exp.title,
                amountPaise: exp.amountPaise,
                groupName: computed.groupStats[exp.groupId]?.group.name || "Group"
            })),
            ...settlements.map(st => ({
                type: "settlement",
                date: st.date,
                createdAt: st.createdAt,
                actor: computed.memberNameByKey[st.fromKey] || st.fromKey,
                target: computed.memberNameByKey[st.toKey] || st.toKey,
                amountPaise: st.amountPaise,
                groupName: computed.groupStats[st.groupId]?.group.name || "Group"
            }))
        ]
            .sort((a, b) => b.date.localeCompare(a.date) || b.createdAt.localeCompare(a.createdAt))
            .slice(0, 6);

        if (combined.length === 0) {
            activityList.replaceChildren();
            activityEmpty.hidden = false;
        } else {
            activityEmpty.hidden = true;
            const items = combined.map(entry => {
                const li = document.createElement("li");
                li.className = "activity-item";
                const p = document.createElement("p");

                if (entry.type === "expense") {
                    const actorEl = document.createElement("strong");
                    actorEl.textContent = entry.actor;
                    const titleEl = document.createElement("strong");
                    titleEl.textContent = entry.title;
                    const groupEl = document.createElement("em");
                    groupEl.textContent = entry.groupName;

                    p.append(
                        actorEl,
                        " added ",
                        titleEl,
                        ` (${formatMoney(entry.amountPaise, currency)}) in `,
                        groupEl,
                        "."
                    );
                } else {
                    const actorEl = document.createElement("strong");
                    actorEl.textContent = entry.actor;
                    const amtEl = document.createElement("strong");
                    amtEl.textContent = formatMoney(entry.amountPaise, currency);
                    const targetEl = document.createElement("strong");
                    targetEl.textContent = entry.target;
                    const groupEl = document.createElement("em");
                    groupEl.textContent = entry.groupName;

                    p.append(actorEl, " settled ", amtEl, " with ", targetEl, " in ", groupEl, ".");
                }

                const timeEl = document.createElement("time");
                timeEl.dateTime = entry.date;
                timeEl.textContent = formatDate(entry.date);

                li.append(p, timeEl);
                return li;
            });
            activityList.replaceChildren(...items);
        }
    }

    function renderPendingMembersChips() {
        const list = document.querySelector("#pending-members-list");
        if (!list || !currentSnapshot) return;

        const { user } = currentSnapshot;
        const userKey = getUserIdentityKey(user);

        // Creator is always included automatically and first
        const allChips = [
            { name: user.name, email: user.email, isCreator: true },
            ...pendingMembers.filter(m => buildMemberKey(m.email) !== userKey)
        ];

        const chipNodes = allChips.map(member => {
            const li = document.createElement("li");
            li.className = "member-chip";

            const label = document.createElement("span");
            label.textContent = member.isCreator
                ? `${member.name} (${member.email}) • Creator`
                : `${member.name} (${member.email})`;
            li.appendChild(label);

            if (!member.isCreator) {
                const removeBtn = document.createElement("button");
                removeBtn.type = "button";
                removeBtn.className = "chip-remove-btn";
                removeBtn.textContent = "×";
                removeBtn.setAttribute("aria-label", `Remove ${member.name}`);
                removeBtn.addEventListener("click", () => {
                    pendingMembers = pendingMembers.filter(
                        m => buildMemberKey(m.email) !== buildMemberKey(member.email)
                    );
                    renderPendingMembersChips();
                });
                li.appendChild(removeBtn);
            }

            return li;
        });

        list.replaceChildren(...chipNodes);
    }

    function renderGroups() {
        const { user, computed } = currentSnapshot;
        const currency = user.currency || "INR";
        const groupsGrid = document.querySelector("#groups-grid");
        const groupsEmpty = document.querySelector("#groups-empty");

        renderPendingMembersChips();

        if (computed.userGroups.length === 0) {
            groupsGrid.replaceChildren();
            groupsEmpty.hidden = false;
            return;
        }

        groupsEmpty.hidden = true;
        const cards = computed.userGroups.map(group => {
            const stats = computed.groupStats[group.id];
            const card = document.createElement("article");
            card.className = "card group-card";

            const header = document.createElement("header");
            header.className = "group-card-header";
            const title = document.createElement("h3");
            title.textContent = group.name;
            const badge = document.createElement("span");
            badge.className = "badge category-badge";
            badge.textContent = CATEGORY_LABELS[group.category] || group.category;
            header.append(title, badge);

            const membersMeta = document.createElement("p");
            membersMeta.className = "group-card-meta";
            membersMeta.append("Members: ");
            const membersCount = document.createElement("strong");
            membersCount.textContent = String(group.members.length);
            membersMeta.appendChild(membersCount);

            const totalMeta = document.createElement("p");
            totalMeta.className = "group-card-meta";
            totalMeta.append("Total Expenses: ");
            const totalStrong = document.createElement("strong");
            totalStrong.textContent = formatMoney(stats.totalExpensesPaise, currency);
            totalMeta.appendChild(totalStrong);

            const balanceMeta = document.createElement("p");
            balanceMeta.className = "group-card-balance";
            balanceMeta.append("Your Balance: ");
            const balanceStrong = document.createElement("strong");
            if (stats.userNetPaise > 0) {
                balanceStrong.className = "balance-positive";
                balanceStrong.textContent = `${formatSignedMoney(stats.userNetPaise, currency)} (Owed to you)`;
            } else if (stats.userNetPaise < 0) {
                balanceStrong.className = "balance-negative";
                balanceStrong.textContent = `${formatSignedMoney(stats.userNetPaise, currency)} (You owe)`;
            } else {
                balanceStrong.className = "balance-zero";
                balanceStrong.textContent = `${formatMoney(0, currency)} (Settled)`;
            }
            balanceMeta.appendChild(balanceStrong);

            const footer = document.createElement("footer");
            footer.className = "group-card-footer";
            const openLink = document.createElement("a");
            openLink.href = `#group/${group.id}`;
            openLink.className = "btn btn-outline";
            openLink.textContent = "Open Group Details";
            footer.appendChild(openLink);

            card.append(header, membersMeta, totalMeta, balanceMeta, footer);
            return card;
        });

        groupsGrid.replaceChildren(...cards);

        if (activeGroupId) {
            renderGroupDetails(activeGroupId);
        }
    }

    function renderGroupDetails(groupId) {
        const { user, computed } = currentSnapshot;
        const currency = user.currency || "INR";
        const stats = computed.groupStats[groupId];

        if (!stats) {
            groupDetailsSection.hidden = true;
            showToast("Group not found.", "error");
            navigateTo("#groups");
            return;
        }

        const { group, expenses, netByMember } = stats;

        document.querySelector("#group-details-heading").textContent = `Group Details: ${group.name}`;
        document.querySelector("#group-details-description").textContent =
            group.description || "Shared group expenses and member balances.";
        document.querySelector("#group-details-category").textContent =
            CATEGORY_LABELS[group.category] || group.category;
        if (editGroupBtn) {
            editGroupBtn.hidden = group.createdBy !== user.id;
        }

        // Members
        document.querySelector("#group-members-heading").textContent = `Group Members (${group.members.length})`;
        const membersList = document.querySelector("#group-details-members-list");
        const memberNodes = group.members.map(m => {
            const li = document.createElement("li");
            li.textContent = `${m.name} (${m.email})`;
            return li;
        });
        membersList.replaceChildren(...memberNodes);

        // Expenses
        const expEmpty = document.querySelector("#group-details-expenses-empty");
        const expTable = document.querySelector("#group-details-expenses-table");
        const expTbody = document.querySelector("#group-details-expenses-tbody");

        const sortedGroupExpenses = [...expenses].sort(
            (a, b) => b.date.localeCompare(a.date) || b.createdAt.localeCompare(a.createdAt)
        );

        if (sortedGroupExpenses.length === 0) {
            expTbody.replaceChildren();
            expEmpty.hidden = false;
            expTable.hidden = true;
        } else {
            expEmpty.hidden = true;
            expTable.hidden = false;
            const rows = sortedGroupExpenses.map(exp => {
                const tr = document.createElement("tr");
                const tdTitle = document.createElement("td");
                tdTitle.textContent = exp.title;
                const tdPaid = document.createElement("td");
                tdPaid.textContent = computed.memberNameByKey[exp.paidByKey] || exp.paidByKey;
                const tdDate = document.createElement("td");
                const timeEl = document.createElement("time");
                timeEl.dateTime = exp.date;
                timeEl.textContent = formatDate(exp.date);
                tdDate.appendChild(timeEl);
                const tdSplit = document.createElement("td");
                tdSplit.textContent = SPLIT_LABELS[exp.splitMethod] || exp.splitMethod;
                const tdAmt = document.createElement("td");
                tdAmt.textContent = formatMoney(exp.amountPaise, currency);

                tr.append(tdTitle, tdPaid, tdDate, tdSplit, tdAmt);
                return tr;
            });
            expTbody.replaceChildren(...rows);
        }

        // Balances
        const balTbody = document.querySelector("#group-details-balances-tbody");
        const balRows = group.members.map(member => {
            const key = buildMemberKey(member.email);
            const net = netByMember[key] || 0;
            const tr = document.createElement("tr");

            const tdMember = document.createElement("td");
            tdMember.textContent = member.name;

            const tdStatus = document.createElement("td");
            if (net > 0) tdStatus.textContent = "Should receive money";
            else if (net < 0) tdStatus.textContent = "Owes money";
            else tdStatus.textContent = "Settled";

            const tdBal = buildBalanceCell(net, currency);
            tr.append(tdMember, tdStatus, tdBal);
            return tr;
        });
        balTbody.replaceChildren(...balRows);

        groupDetailsSection.hidden = false;
    }

    // -----------------------------------------------------------------------
    // Expense Form Dynamic Controls (Group -> Paid By, Participants, Split UI)
    // -----------------------------------------------------------------------
    function getSelectedExpenseGroup() {
        const groupId = expenseGroupSelect.value;
        return currentSnapshot?.computed.groupStats[groupId]?.group || null;
    }

    function getCheckedParticipantKeys() {
        return [...expenseParticipantsList.querySelectorAll('input[type="checkbox"]:checked')].map(
            cb => cb.value
        );
    }

    function renderSplitMethodDetails() {
        const selectedMethod =
            document.querySelector('input[name="split_method"]:checked')?.value || "equal";
        const equalPanel = document.querySelector("#equal-split-fields");
        const exactPanel = document.querySelector("#exact-split-fields");
        const percentPanel = document.querySelector("#percentage-split-fields");

        equalPanel.hidden = selectedMethod !== "equal";
        exactPanel.hidden = selectedMethod !== "exact";
        percentPanel.hidden = selectedMethod !== "percentage";

        const group = getSelectedExpenseGroup();
        const checkedKeys = getCheckedParticipantKeys();
        const currency = currentSnapshot?.user.currency || "INR";
        const amountPaise = toPaise(expenseAmountInput.value);
        const validAmount = Number.isFinite(amountPaise) && amountPaise > 0;

        // Equal Preview
        const equalPreviewInput = document.querySelector("#equal-per-person-share");
        const equalPreviewList = document.querySelector("#equal-split-preview-list");
        if (!group || checkedKeys.length === 0 || !validAmount) {
            equalPreviewInput.value = "Enter amount and select participants";
            equalPreviewList.replaceChildren();
        } else {
            const shares = computeEqualShares(amountPaise, checkedKeys);
            const firstShare = shares[checkedKeys[0]];
            equalPreviewInput.value = `${formatMoney(firstShare, currency)} per person`;
            const previewNodes = checkedKeys.map(key => {
                const li = document.createElement("li");
                const name = currentSnapshot.computed.memberNameByKey[key] || key;
                li.textContent = `${name}: ${formatMoney(shares[key], currency)}`;
                return li;
            });
            equalPreviewList.replaceChildren(...previewNodes);
        }

        // Exact Split Inputs (only for checked participants; preserve entered values)
        const exactInputsContainer = document.querySelector("#exact-split-inputs");
        const existingExactValues = {};
        exactInputsContainer.querySelectorAll("input").forEach(inp => {
            existingExactValues[inp.dataset.memberKey] = inp.value;
        });

        const exactNodes = checkedKeys.map(key => {
            const name = currentSnapshot.computed.memberNameByKey[key] || key;
            const div = document.createElement("div");
            div.className = "form-group";
            const id = `exact-input-${key.replace(/[^a-z0-9]/gi, "_")}`;

            const label = document.createElement("label");
            label.setAttribute("for", id);
            label.textContent = `${name} (${CURRENCY_SYMBOLS[currency] || "₹"})`;

            const input = document.createElement("input");
            input.type = "number";
            input.id = id;
            input.step = "0.01";
            input.min = "0";
            input.placeholder = "0.00";
            input.dataset.memberKey = key;
            if (existingExactValues[key] !== undefined) {
                input.value = existingExactValues[key];
            }
            input.addEventListener("input", updateExactRemainingReadout);

            div.append(label, input);
            return div;
        });
        exactInputsContainer.replaceChildren(...exactNodes);
        updateExactRemainingReadout();

        // Percentage Split Inputs (only for checked participants; preserve entered values)
        const pctInputsContainer = document.querySelector("#percentage-split-inputs");
        const existingPctValues = {};
        pctInputsContainer.querySelectorAll("input").forEach(inp => {
            existingPctValues[inp.dataset.memberKey] = inp.value;
        });

        const pctNodes = checkedKeys.map(key => {
            const name = currentSnapshot.computed.memberNameByKey[key] || key;
            const div = document.createElement("div");
            div.className = "form-group";
            const id = `pct-input-${key.replace(/[^a-z0-9]/gi, "_")}`;

            const label = document.createElement("label");
            label.setAttribute("for", id);
            label.textContent = `${name} (%)`;

            const input = document.createElement("input");
            input.type = "number";
            input.id = id;
            input.step = "0.01";
            input.min = "0";
            input.max = "100";
            input.placeholder = "0";
            input.dataset.memberKey = key;
            if (existingPctValues[key] !== undefined) {
                input.value = existingPctValues[key];
            }
            input.addEventListener("input", updatePercentageTotalReadout);

            div.append(label, input);
            return div;
        });
        pctInputsContainer.replaceChildren(...pctNodes);
        updatePercentageTotalReadout();
    }

    function updateExactRemainingReadout() {
        const currency = currentSnapshot?.user.currency || "INR";
        const totalPaise = toPaise(expenseAmountInput.value);
        const inputs = [...document.querySelectorAll("#exact-split-inputs input")];
        const sumPaise = inputs.reduce((sum, inp) => {
            const val = inp.value.trim() === "" ? 0 : toPaise(inp.value);
            return sum + (Number.isFinite(val) ? val : 0);
        }, 0);

        const display = document.querySelector("#exact-remaining-display");
        if (!Number.isFinite(totalPaise) || totalPaise <= 0) {
            display.textContent = "Enter a total expense amount above.";
            return;
        }
        const remaining = totalPaise - sumPaise;
        if (remaining === 0) {
            display.textContent = `Exact match: ${formatMoney(totalPaise, currency)} allocated.`;
        } else if (remaining > 0) {
            display.textContent = `Remaining to allocate: ${formatMoney(remaining, currency)}`;
        } else {
            display.textContent = `Overallocated by: ${formatMoney(Math.abs(remaining), currency)}`;
        }
    }

    function updatePercentageTotalReadout() {
        const inputs = [...document.querySelectorAll("#percentage-split-inputs input")];
        const sumBps = inputs.reduce((sum, inp) => {
            const val = inp.value.trim() === "" ? 0 : toBasisPoints(inp.value);
            return sum + (Number.isFinite(val) ? val : 0);
        }, 0);
        const display = document.querySelector("#percentage-total-display");
        const remainingPct = ((10000 - sumBps) / 100).toFixed(2);
        const totalPct = (sumBps / 100).toFixed(2);
        display.textContent =
            sumBps === 10000
                ? "Total: 100.00% (exact match)"
                : `Total: ${totalPct}% (remaining: ${remainingPct}%)`;
    }

    function populateExpenseGroupDependentControls() {
        const group = getSelectedExpenseGroup();
        const prevPaidBy = expensePaidBySelect.value;

        const paidByDefault = document.createElement("option");
        paidByDefault.value = "";
        paidByDefault.textContent = group ? "Select the person who paid" : "Select a group first";

        if (!group) {
            expensePaidBySelect.replaceChildren(paidByDefault);
            const emptyMsg = document.createElement("p");
            emptyMsg.className = "empty-state";
            emptyMsg.textContent = "Select a group first to choose participants.";
            expenseParticipantsList.replaceChildren(emptyMsg);
            renderSplitMethodDetails();
            return;
        }

        const paidByOptions = group.members.map(member => {
            const opt = document.createElement("option");
            opt.value = buildMemberKey(member.email);
            opt.textContent = member.name;
            return opt;
        });
        expensePaidBySelect.replaceChildren(paidByDefault, ...paidByOptions);

        const userKey = currentSnapshot.computed.userKey;
        if (group.members.some(m => buildMemberKey(m.email) === prevPaidBy)) {
            expensePaidBySelect.value = prevPaidBy;
        } else if (group.members.some(m => buildMemberKey(m.email) === userKey)) {
            expensePaidBySelect.value = userKey;
        }

        const participantCheckboxes = group.members.map(member => {
            const key = buildMemberKey(member.email);
            const wrapper = document.createElement("div");
            wrapper.className = "checkbox-item";

            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.id = `participant-${key.replace(/[^a-z0-9]/gi, "_")}`;
            cb.name = "participants";
            cb.value = key;
            cb.checked = true;
            cb.addEventListener("change", () => {
                clearFieldError(null, document.querySelector("#expense-participants-error"));
                renderSplitMethodDetails();
            });

            const label = document.createElement("label");
            label.setAttribute("for", cb.id);
            label.textContent = member.name;

            wrapper.append(cb, label);
            return wrapper;
        });

        expenseParticipantsList.replaceChildren(...participantCheckboxes);
        renderSplitMethodDetails();
    }

    function renderExpensesSection() {
        const { user, computed, expenses } = currentSnapshot;
        const currency = user.currency || "INR";

        // Populate Group select in Add Expense form
        const prevGroup = expenseGroupSelect.value;
        const defaultOpt = document.createElement("option");
        defaultOpt.value = "";
        defaultOpt.textContent = computed.userGroups.length ? "Choose a group" : "Create a group first";
        const groupOpts = computed.userGroups.map(g => {
            const opt = document.createElement("option");
            opt.value = g.id;
            opt.textContent = g.name;
            return opt;
        });
        expenseGroupSelect.replaceChildren(defaultOpt, ...groupOpts);
        if (computed.userGroups.some(g => g.id === prevGroup)) {
            expenseGroupSelect.value = prevGroup;
        } else if (computed.userGroups.length === 1) {
            expenseGroupSelect.value = computed.userGroups[0].id;
        }

        if (!expenseDateInput.value) {
            expenseDateInput.value = todayISO();
        }

        populateExpenseGroupDependentControls();

        // Populate Filter by Group dropdown
        const filterGroupSelect = document.querySelector("#expense-filter-group");
        const prevFilterGroup = filterGroupSelect.value || "all";
        const allOpt = document.createElement("option");
        allOpt.value = "all";
        allOpt.textContent = "All Groups";
        const filterOpts = computed.userGroups.map(g => {
            const opt = document.createElement("option");
            opt.value = g.id;
            opt.textContent = g.name;
            return opt;
        });
        filterGroupSelect.replaceChildren(allOpt, ...filterOpts);
        filterGroupSelect.value = computed.userGroups.some(g => g.id === prevFilterGroup)
            ? prevFilterGroup
            : "all";

        renderExpensesTable(expenses, computed, currency);
    }

    function renderExpensesTable(allExpenses, computed, currency) {
        const filterGroup = document.querySelector("#expense-filter-group").value;
        const filterSplit = document.querySelector("#expense-filter-split").value;
        const sortBy = document.querySelector("#expense-sort-select").value;

        let filtered = allExpenses.filter(exp => {
            if (filterGroup !== "all" && exp.groupId !== filterGroup) return false;
            if (filterSplit !== "all" && exp.splitMethod !== filterSplit) return false;
            return true;
        });

        filtered = [...filtered].sort((a, b) => {
            if (sortBy === "date-asc") return a.date.localeCompare(b.date);
            if (sortBy === "amount-desc") return b.amountPaise - a.amountPaise;
            if (sortBy === "amount-asc") return a.amountPaise - b.amountPaise;
            return b.date.localeCompare(a.date) || b.createdAt.localeCompare(a.createdAt);
        });

        const tbody = document.querySelector("#all-expenses-tbody");
        const empty = document.querySelector("#all-expenses-empty");
        const table = document.querySelector("#all-expenses-table");

        if (filtered.length === 0) {
            tbody.replaceChildren();
            empty.hidden = false;
            table.hidden = true;
            return;
        }

        empty.hidden = true;
        table.hidden = false;

        const rows = filtered.map(exp => {
            const tr = document.createElement("tr");
            const tdTitle = document.createElement("td");
            tdTitle.textContent = exp.title;
            const tdAmount = document.createElement("td");
            tdAmount.textContent = formatMoney(exp.amountPaise, currency);
            const tdGroup = document.createElement("td");
            tdGroup.textContent = computed.groupStats[exp.groupId]?.group.name || "Group";
            const tdPayer = document.createElement("td");
            tdPayer.textContent = computed.memberNameByKey[exp.paidByKey] || exp.paidByKey;
            const tdDate = document.createElement("td");
            const timeEl = document.createElement("time");
            timeEl.dateTime = exp.date;
            timeEl.textContent = formatDate(exp.date);
            tdDate.appendChild(timeEl);
            const tdSplit = document.createElement("td");
            tdSplit.textContent = SPLIT_LABELS[exp.splitMethod] || exp.splitMethod;

            const tdAction = document.createElement("td");
            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn btn-danger btn-small";
            delBtn.textContent = "Delete";
            delBtn.addEventListener("click", async () => {
                const result = await openConfirmModal({
                    title: "Delete Expense",
                    message: `Are you sure you want to delete "${exp.title}" (${formatMoney(exp.amountPaise, currency)})?`,
                    confirmText: "Delete",
                    danger: true
                });
                if (!result.confirmed) return;
                try {
                    await api.deleteExpense(exp.id);
                    await refreshSnapshot();
                    showToast("Expense deleted.", "info");
                } catch (err) {
                    if (!err.isNetworkError && err.status !== 401) {
                        showToast(err.message, "error");
                    }
                }
            });
            tdAction.appendChild(delBtn);

            tr.append(tdTitle, tdAmount, tdGroup, tdPayer, tdDate, tdSplit, tdAction);
            return tr;
        });

        tbody.replaceChildren(...rows);
    }

    function renderBalancesSection() {
        const { user, computed } = currentSnapshot;
        const currency = user.currency || "INR";

        document.querySelector("#balances-total-owe").textContent = formatMoney(
            computed.totalYouOwePaise,
            currency
        );
        document.querySelector("#balances-total-owed").textContent = formatMoney(
            computed.totalOwedToYouPaise,
            currency
        );

        const netCard = document.querySelector("#balances-net-card");
        const netValue = document.querySelector("#balances-net-value");
        const netLabel = document.querySelector("#balances-net-label");

        netCard.classList.remove("summary-card--positive", "summary-card--negative", "summary-card--neutral");
        netValue.classList.remove("balance-positive", "balance-negative", "balance-zero");

        if (computed.netBalancePaise > 0) {
            netCard.classList.add("summary-card--positive");
            netValue.classList.add("balance-positive");
            netValue.textContent = formatSignedMoney(computed.netBalancePaise, currency);
            netLabel.textContent = "Owed to you overall";
        } else if (computed.netBalancePaise < 0) {
            netCard.classList.add("summary-card--negative");
            netValue.classList.add("balance-negative");
            netValue.textContent = formatSignedMoney(computed.netBalancePaise, currency);
            netLabel.textContent = "You owe overall";
        } else {
            netCard.classList.add("summary-card--neutral");
            netValue.classList.add("balance-zero");
            netValue.textContent = formatMoney(0, currency);
            netLabel.textContent = "Settled";
        }

        // Individual Member Balances
        const indTbody = document.querySelector("#individual-balances-tbody");
        const indEmpty = document.querySelector("#individual-balances-empty");
        const indTable = document.querySelector("#individual-balances-table");

        if (computed.individualBalances.length === 0) {
            indTbody.replaceChildren();
            indEmpty.hidden = false;
            indTable.hidden = true;
        } else {
            indEmpty.hidden = true;
            indTable.hidden = false;
            const rows = computed.individualBalances.map(item => {
                const tr = document.createElement("tr");
                const tdName = document.createElement("td");
                tdName.textContent = item.name;
                const tdStatus = document.createElement("td");
                if (item.netPaise > 0) tdStatus.textContent = "Owed to you";
                else if (item.netPaise < 0) tdStatus.textContent = "You owe";
                else tdStatus.textContent = "Settled";

                const tdAmt = buildBalanceCell(item.netPaise, currency);
                tr.append(tdName, tdStatus, tdAmt);
                return tr;
            });
            indTbody.replaceChildren(...rows);
        }

        // Group-Wise Balances
        const grpTbody = document.querySelector("#group-wise-balances-tbody");
        const grpEmpty = document.querySelector("#group-wise-balances-empty");
        const grpTable = document.querySelector("#group-wise-balances-table");

        if (computed.userGroups.length === 0) {
            grpTbody.replaceChildren();
            grpEmpty.hidden = false;
            grpTable.hidden = true;
        } else {
            grpEmpty.hidden = true;
            grpTable.hidden = false;
            const rows = computed.userGroups.map(group => {
                const net = computed.groupStats[group.id].userNetPaise;
                const tr = document.createElement("tr");

                const tdName = document.createElement("td");
                tdName.textContent = group.name;
                const tdCat = document.createElement("td");
                tdCat.textContent = CATEGORY_LABELS[group.category] || group.category;
                const tdStatus = document.createElement("td");
                if (net > 0) tdStatus.textContent = "Owed to you";
                else if (net < 0) tdStatus.textContent = "You owe";
                else tdStatus.textContent = "Settled";

                const tdAmt = buildBalanceCell(net, currency);
                tr.append(tdName, tdCat, tdStatus, tdAmt);
                return tr;
            });
            grpTbody.replaceChildren(...rows);
        }
    }

    function renderSettleUpSection() {
        const { user, computed, settlements } = currentSnapshot;
        const currency = user.currency || "INR";

        async function handleSettleClick(transfer) {
            const result = await openConfirmModal({
                title: "Record Settlement",
                message: `Record payment from ${transfer.fromName} to ${transfer.toName} (full balance: ${formatMoney(transfer.amountPaise, currency)}). You can also enter a partial amount.`,
                confirmText: "Mark as Settled",
                allowAmount: true,
                maxPaise: transfer.amountPaise,
                defaultPaise: transfer.amountPaise,
                currency
            });
            if (!result.confirmed) return;
            try {
                await api.createSettlement({
                    fromKey: transfer.fromId,
                    toKey: transfer.toId,
                    amountPaise: result.amountPaise,
                    groupId: transfer.groupId || null
                });
                await refreshSnapshot();
                showToast(
                    `Settled ${formatMoney(result.amountPaise, currency)} between ${transfer.fromName} and ${transfer.toName}.`,
                    "success"
                );
            } catch (err) {
                if (!err.isNetworkError && err.status !== 401) {
                    showToast(err.message, "error");
                }
            }
        }

        // Pending Transactions (Group-level transfers)
        const pendingTbody = document.querySelector("#pending-transactions-tbody");
        const pendingEmpty = document.querySelector("#pending-transactions-empty");
        const pendingTable = document.querySelector("#pending-transactions-table");

        if (computed.pendingTransactions.length === 0) {
            pendingTbody.replaceChildren();
            pendingEmpty.hidden = false;
            pendingTable.hidden = true;
        } else {
            pendingEmpty.hidden = true;
            pendingTable.hidden = false;
            const rows = computed.pendingTransactions.map(tx => {
                const tr = document.createElement("tr");
                const tdFrom = document.createElement("td");
                tdFrom.textContent = tx.fromName;
                const tdTo = document.createElement("td");
                tdTo.textContent = tx.toName;
                const tdGroup = document.createElement("td");
                tdGroup.textContent = tx.groupName;

                const tdAmt = document.createElement("td");
                if (tx.fromId === computed.userKey) tdAmt.className = "balance-negative";
                else if (tx.toId === computed.userKey) tdAmt.className = "balance-positive";
                tdAmt.textContent = formatMoney(tx.amountPaise, currency);

                const tdAction = document.createElement("td");
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-primary btn-small";
                btn.textContent = "Mark as Settled";
                btn.addEventListener("click", () => handleSettleClick(tx));
                tdAction.appendChild(btn);

                tr.append(tdFrom, tdTo, tdGroup, tdAmt, tdAction);
                return tr;
            });
            pendingTbody.replaceChildren(...rows);
        }

        // Optimized Settlement Plan (Greedy Debt Simplification in integer paise)
        const optTbody = document.querySelector("#optimized-settlement-tbody");
        const optEmpty = document.querySelector("#optimized-settlement-empty");
        const optTable = document.querySelector("#optimized-settlement-table");

        if (computed.optimizedPlan.length === 0) {
            optTbody.replaceChildren();
            optEmpty.hidden = false;
            optTable.hidden = true;
        } else {
            optEmpty.hidden = true;
            optTable.hidden = false;
            const rows = computed.optimizedPlan.map((tx, idx) => {
                const tr = document.createElement("tr");
                const tdStep = document.createElement("td");
                tdStep.textContent = String(idx + 1);
                const tdFrom = document.createElement("td");
                tdFrom.textContent = tx.fromName;
                const tdTo = document.createElement("td");
                tdTo.textContent = tx.toName;
                const tdAmt = document.createElement("td");
                if (tx.fromId === computed.userKey) tdAmt.className = "balance-negative";
                else if (tx.toId === computed.userKey) tdAmt.className = "balance-positive";
                tdAmt.textContent = formatMoney(tx.amountPaise, currency);

                const tdAction = document.createElement("td");
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-secondary btn-small";
                btn.textContent = "Mark as Settled";
                btn.addEventListener("click", () => handleSettleClick(tx));
                tdAction.appendChild(btn);

                tr.append(tdStep, tdFrom, tdTo, tdAmt, tdAction);
                return tr;
            });
            optTbody.replaceChildren(...rows);
        }

        // Settlement History
        const histTbody = document.querySelector("#settlement-history-tbody");
        const histEmpty = document.querySelector("#settlement-history-empty");
        const histTable = document.querySelector("#settlement-history-table");

        if (settlements.length === 0) {
            histTbody.replaceChildren();
            histEmpty.hidden = false;
            histTable.hidden = true;
        } else {
            histEmpty.hidden = true;
            histTable.hidden = false;
            const rows = settlements.map(st => {
                const tr = document.createElement("tr");
                const tdFrom = document.createElement("td");
                tdFrom.textContent = computed.memberNameByKey[st.fromKey] || st.fromKey;
                const tdTo = document.createElement("td");
                tdTo.textContent = computed.memberNameByKey[st.toKey] || st.toKey;
                const tdGroup = document.createElement("td");
                tdGroup.textContent = computed.groupStats[st.groupId]?.group.name || "Group";
                const tdDate = document.createElement("td");
                const timeEl = document.createElement("time");
                timeEl.dateTime = st.date;
                timeEl.textContent = formatDate(st.date);
                tdDate.appendChild(timeEl);
                const tdAmt = document.createElement("td");
                tdAmt.textContent = formatMoney(st.amountPaise, currency);
                const tdStatus = document.createElement("td");
                const badge = document.createElement("span");
                badge.className = "badge status-settled";
                badge.textContent = "Settled";
                tdStatus.appendChild(badge);

                tr.append(tdFrom, tdTo, tdGroup, tdDate, tdAmt, tdStatus);
                return tr;
            });
            histTbody.replaceChildren(...rows);
        }
    }

    function renderGlobalSearchResults() {
        const query = globalSearchInput.value.trim().toLowerCase();
        if (!query || !currentSnapshot) {
            searchResultsSection.hidden = true;
            searchResultsContent.replaceChildren();
            return;
        }

        const { user, computed, expenses } = currentSnapshot;
        const currency = user.currency || "INR";

        const matchedGroups = computed.userGroups.filter(
            g =>
                g.name.toLowerCase().includes(query) ||
                g.description.toLowerCase().includes(query) ||
                (CATEGORY_LABELS[g.category] || "").toLowerCase().includes(query)
        );

        const matchedExpenses = expenses.filter(exp => {
            const groupName = computed.groupStats[exp.groupId]?.group.name || "";
            const payerName = computed.memberNameByKey[exp.paidByKey] || "";
            return (
                exp.title.toLowerCase().includes(query) ||
                exp.description.toLowerCase().includes(query) ||
                groupName.toLowerCase().includes(query) ||
                payerName.toLowerCase().includes(query)
            );
        });

        const matchedMembers = Object.entries(computed.memberNameByKey)
            .filter(([email, name]) => name.toLowerCase().includes(query) || email.toLowerCase().includes(query))
            .map(([email, name]) => ({ email, name }));

        searchResultsSection.hidden = false;

        if (matchedGroups.length === 0 && matchedExpenses.length === 0 && matchedMembers.length === 0) {
            const empty = document.createElement("p");
            empty.className = "empty-state";
            empty.textContent = `No groups, expenses, or members matched "${globalSearchInput.value.trim()}".`;
            searchResultsContent.replaceChildren(empty);
            return;
        }

        const blocks = [];

        if (matchedGroups.length > 0) {
            const col = document.createElement("div");
            col.className = "search-result-group";
            const h3 = document.createElement("h3");
            h3.textContent = `Groups (${matchedGroups.length})`;
            const ul = document.createElement("ul");
            ul.className = "search-result-list";
            matchedGroups.forEach(g => {
                const li = document.createElement("li");
                li.className = "search-result-item";
                const link = document.createElement("a");
                link.href = `#group/${g.id}`;
                link.textContent = `${g.name} (${CATEGORY_LABELS[g.category] || g.category})`;
                li.appendChild(link);
                ul.appendChild(li);
            });
            col.append(h3, ul);
            blocks.push(col);
        }

        if (matchedExpenses.length > 0) {
            const col = document.createElement("div");
            col.className = "search-result-group";
            const h3 = document.createElement("h3");
            h3.textContent = `Expenses (${matchedExpenses.length})`;
            const ul = document.createElement("ul");
            ul.className = "search-result-list";
            matchedExpenses.slice(0, 6).forEach(exp => {
                const li = document.createElement("li");
                li.className = "search-result-item";
                const link = document.createElement("a");
                link.href = "#expenses";
                link.textContent = `${exp.title} — ${formatMoney(exp.amountPaise, currency)}`;
                li.appendChild(link);
                ul.appendChild(li);
            });
            col.append(h3, ul);
            blocks.push(col);
        }

        if (matchedMembers.length > 0) {
            const col = document.createElement("div");
            col.className = "search-result-group";
            const h3 = document.createElement("h3");
            h3.textContent = `Members (${matchedMembers.length})`;
            const ul = document.createElement("ul");
            ul.className = "search-result-list";
            matchedMembers.forEach(m => {
                const li = document.createElement("li");
                li.className = "search-result-item";
                li.textContent = `${m.name} (${m.email})`;
                ul.appendChild(li);
            });
            col.append(h3, ul);
            blocks.push(col);
        }

        searchResultsContent.replaceChildren(...blocks);
    }

    async function refreshSnapshot() {
        currentSnapshot = await api.getAppSnapshot();
        if (!currentSnapshot) return;

        renderHeaderAndProfile();
        renderNotifications();
        renderDashboard();
        renderGroups();
        renderExpensesSection();
        renderBalancesSection();
        renderSettleUpSection();
        renderGlobalSearchResults();
    }

    // -----------------------------------------------------------------------
    // Auth Forms: Register & Login
    // -----------------------------------------------------------------------
    registerForm?.addEventListener("submit", async event => {
        event.preventDefault();
        clearFormErrors(registerForm);
        const banner = document.querySelector("#register-form-error");
        setFormBannerError(banner, "");

        const nameInput = document.querySelector("#register-full-name");
        const emailInput = document.querySelector("#register-email");
        const passInput = document.querySelector("#register-password");
        const confirmInput = document.querySelector("#register-confirm-password");

        let valid = true;
        if (nameInput.value.trim().length < 2) {
            setFieldError(nameInput, document.querySelector("#register-name-error"), "Enter at least 2 characters.");
            valid = false;
        }
        if (!isValidEmail(emailInput.value)) {
            setFieldError(emailInput, document.querySelector("#register-email-error"), "Enter a valid email address.");
            valid = false;
        }
        if (passInput.value.length < 8) {
            setFieldError(passInput, document.querySelector("#register-password-error"), "Password must be at least 8 characters.");
            valid = false;
        }
        if (confirmInput.value !== passInput.value) {
            setFieldError(confirmInput, document.querySelector("#register-confirm-error"), "Passwords do not match.");
            valid = false;
        }
        if (!valid) return;

        try {
            await api.register({
                fullName: nameInput.value,
                email: emailInput.value,
                password: passInput.value
            });
            registerForm.reset();
            showToast("Account created! Please sign in.", "success");
            navigateTo("#login");
        } catch (err) {
            setFormBannerError(banner, err.message);
        }
    });

    loginForm?.addEventListener("submit", async event => {
        event.preventDefault();
        clearFormErrors(loginForm);
        const banner = document.querySelector("#login-form-error");
        setFormBannerError(banner, "");

        const emailInput = document.querySelector("#login-email");
        const passInput = document.querySelector("#login-password");

        let valid = true;
        if (!isValidEmail(emailInput.value)) {
            setFieldError(emailInput, document.querySelector("#login-email-error"), "Enter a valid email address.");
            valid = false;
        }
        if (!passInput.value) {
            setFieldError(passInput, document.querySelector("#login-password-error"), "Enter your password.");
            valid = false;
        }
        if (!valid) return;

        try {
            await api.login({ email: emailInput.value, password: passInput.value });
            loginForm.reset();
            showToast("Welcome back to RoomSplit!", "success");
            navigateTo("#dashboard");
        } catch (err) {
            setFormBannerError(banner, err.message);
        }
    });

    // Load Sample Data Buttons
    document.querySelector("#auth-load-sample-btn")?.addEventListener("click", async () => {
        try {
            await api.loadSampleData({ fromAuthScreen: true });
            showToast("Sample data loaded (signed in as Aarav Sharma).", "success");
            navigateTo("#dashboard");
        } catch (err) {
            setFormBannerError(document.querySelector("#login-form-error"), err.message);
        }
    });

    document.querySelector("#dashboard-load-sample-btn")?.addEventListener("click", async () => {
        try {
            const res = await api.loadSampleData({ fromAuthScreen: false });
            await refreshSnapshot();
            showToast(
                res.added ? "Sample groups and expenses loaded!" : "Sample data is already loaded.",
                "info"
            );
        } catch (err) {
            showToast(err.message, "info");
        }
    });

    // -----------------------------------------------------------------------
    // Group Creation Handlers
    // -----------------------------------------------------------------------
    const newMemberNameInput = document.querySelector("#new-member-name-input");
    const newMemberEmailInput = document.querySelector("#new-member-input");
    const newMemberError = document.querySelector("#new-member-error");

    document.querySelector("#add-member-btn")?.addEventListener("click", () => {
        clearFieldError(newMemberNameInput, newMemberError);
        clearFieldError(newMemberEmailInput, null);

        const name = newMemberNameInput.value.trim();
        const email = newMemberEmailInput.value.trim().toLowerCase();

        if (name.length < 2) {
            setFieldError(newMemberNameInput, newMemberError, "Enter the member's name (at least 2 characters).");
            newMemberNameInput.focus();
            return;
        }
        if (!isValidEmail(email)) {
            setFieldError(newMemberEmailInput, newMemberError, "Enter a valid member email address.");
            newMemberEmailInput.focus();
            return;
        }

        const userKey = currentSnapshot ? currentSnapshot.computed.userKey : "";
        if (email === userKey || pendingMembers.some(m => buildMemberKey(m.email) === email)) {
            setFieldError(newMemberEmailInput, newMemberError, "This member email is already in the group.");
            newMemberEmailInput.focus();
            return;
        }

        pendingMembers.push({ name, email });
        renderPendingMembersChips();
        newMemberNameInput.value = "";
        newMemberEmailInput.value = "";
        newMemberNameInput.focus();
    });

    const createGroupForm = document.querySelector("#create-group-form");
    createGroupForm?.addEventListener("submit", async event => {
        event.preventDefault();
        clearFormErrors(createGroupForm);

        const nameInput = document.querySelector("#group-name-input");
        const categorySelect = document.querySelector("#group-category-select");
        const descInput = document.querySelector("#group-description-input");

        let valid = true;
        if (nameInput.value.trim().length < 2) {
            setFieldError(nameInput, document.querySelector("#group-name-error"), "Enter a group name.");
            valid = false;
        }
        if (!categorySelect.value) {
            setFieldError(categorySelect, document.querySelector("#group-category-error"), "Select a category.");
            valid = false;
        }
        if (!valid) return;

        const { user } = currentSnapshot;
        const members = [
            { name: user.name, email: user.email },
            ...pendingMembers.filter(m => buildMemberKey(m.email) !== getUserIdentityKey(user))
        ];

        try {
            await api.createGroup({
                name: nameInput.value,
                category: categorySelect.value,
                description: descInput.value,
                members
            });

            pendingMembers = [];
            createGroupForm.reset();
            await refreshSnapshot();
            showToast("Group created!", "success");
        } catch (err) {
            if (!err.isNetworkError && err.status !== 401) {
                setFieldError(nameInput, document.querySelector("#group-name-error"), err.message);
            }
        }
    });

    // -----------------------------------------------------------------------
    // Expense Form Handlers (Dynamic Split Validation + Filters)
    // -----------------------------------------------------------------------
    expenseGroupSelect?.addEventListener("change", () => {
        clearFieldError(expenseGroupSelect, document.querySelector("#expense-group-error"));
        populateExpenseGroupDependentControls();
    });

    expenseAmountInput?.addEventListener("input", () => {
        clearFieldError(expenseAmountInput, document.querySelector("#expense-amount-error"));
        renderSplitMethodDetails();
    });

    document.querySelectorAll('input[name="split_method"]').forEach(radio => {
        radio.addEventListener("change", renderSplitMethodDetails);
    });

    const addExpenseForm = document.querySelector("#add-expense-form");
    addExpenseForm?.addEventListener("submit", async event => {
        event.preventDefault();
        clearFormErrors(addExpenseForm);

        const titleInput = document.querySelector("#expense-name-input");
        const dateInput = document.querySelector("#expense-date-input");
        const descInput = document.querySelector("#expense-description-input");
        const currency = currentSnapshot.user.currency || "INR";

        let valid = true;
        if (!titleInput.value.trim()) {
            setFieldError(titleInput, document.querySelector("#expense-name-error"), "Enter an expense name.");
            valid = false;
        }

        const amountPaise = toPaise(expenseAmountInput.value);
        if (!Number.isFinite(amountPaise) || amountPaise <= 0) {
            setFieldError(
                expenseAmountInput,
                document.querySelector("#expense-amount-error"),
                "Amount must be greater than 0."
            );
            valid = false;
        }

        const group = getSelectedExpenseGroup();
        if (!group) {
            setFieldError(expenseGroupSelect, document.querySelector("#expense-group-error"), "Select a group.");
            valid = false;
        }

        const paidByKey = expensePaidBySelect.value;
        const payerInGroup =
            group && group.members.some(m => buildMemberKey(m.email) === paidByKey);
        if (!payerInGroup) {
            setFieldError(
                expensePaidBySelect,
                document.querySelector("#expense-paid-by-error"),
                "Select a payer who belongs to the chosen group."
            );
            valid = false;
        }

        if (!dateInput.value) {
            setFieldError(dateInput, document.querySelector("#expense-date-error"), "Select an expense date.");
            valid = false;
        }

        const checkedKeys = getCheckedParticipantKeys();
        if (checkedKeys.length === 0) {
            setFieldError(
                null,
                document.querySelector("#expense-participants-error"),
                "Select at least 1 participant."
            );
            valid = false;
        }

        if (!valid) return;

        const splitMethod =
            document.querySelector('input[name="split_method"]:checked')?.value || "equal";
        let shares = {};

        if (splitMethod === "equal") {
            shares = computeEqualShares(amountPaise, checkedKeys);
        } else if (splitMethod === "exact") {
            const exactInputs = [...document.querySelectorAll("#exact-split-inputs input")];
            let sumPaise = 0;
            for (const inp of exactInputs) {
                const p = toPaise(inp.value);
                if (!Number.isFinite(p) || p < 0) {
                    setFieldError(
                        inp,
                        document.querySelector("#exact-split-error"),
                        "All exact amounts must be 0 or greater."
                    );
                    return;
                }
                shares[inp.dataset.memberKey] = p;
                sumPaise += p;
            }
            if (sumPaise !== amountPaise) {
                setFieldError(
                    null,
                    document.querySelector("#exact-split-error"),
                    `Exact amounts must sum to ${formatMoney(amountPaise, currency)} (currently ${formatMoney(sumPaise, currency)}).`
                );
                return;
            }
        } else if (splitMethod === "percentage") {
            const pctInputs = [...document.querySelectorAll("#percentage-split-inputs input")];
            const entries = [];
            let sumBps = 0;
            for (const inp of pctInputs) {
                const bps = toBasisPoints(inp.value);
                if (!Number.isFinite(bps) || bps < 0 || bps > 10000) {
                    setFieldError(
                        inp,
                        document.querySelector("#percentage-split-error"),
                        "Percentages must be between 0 and 100."
                    );
                    return;
                }
                entries.push({ id: inp.dataset.memberKey, bps });
                sumBps += bps;
            }
            if (sumBps !== 10000) {
                setFieldError(
                    null,
                    document.querySelector("#percentage-split-error"),
                    `Percentages must total 100% (currently ${(sumBps / 100).toFixed(2)}%).`
                );
                return;
            }
            shares = computePercentageShares(amountPaise, entries);
        }

        try {
            await api.createExpense({
                title: titleInput.value,
                amountPaise,
                groupId: group.id,
                paidByKey,
                date: dateInput.value,
                description: descInput.value,
                splitMethod,
                shares
            });

            addExpenseForm.reset();
            expenseDateInput.value = todayISO();
            document.querySelector("#split-method-equal").checked = true;
            await refreshSnapshot();
            showToast("Expense saved and balances updated!", "success");
        } catch (err) {
            if (!err.isNetworkError && err.status !== 401) {
                const splitErr = document.querySelector("#split-validation-error");
                if (splitErr && err.fields?.shares) {
                    splitErr.textContent = err.fields.shares;
                } else {
                    setFieldError(titleInput, document.querySelector("#expense-title-error"), err.message);
                }
            }
        }
    });

    document.querySelector("#expense-filter-group")?.addEventListener("change", () => {
        if (!currentSnapshot) return;
        renderExpensesTable(
            currentSnapshot.expenses,
            currentSnapshot.computed,
            currentSnapshot.user.currency || "INR"
        );
    });

    document.querySelector("#expense-filter-split")?.addEventListener("change", () => {
        if (!currentSnapshot) return;
        renderExpensesTable(
            currentSnapshot.expenses,
            currentSnapshot.computed,
            currentSnapshot.user.currency || "INR"
        );
    });

    document.querySelector("#expense-sort-select")?.addEventListener("change", () => {
        if (!currentSnapshot) return;
        renderExpensesTable(
            currentSnapshot.expenses,
            currentSnapshot.computed,
            currentSnapshot.user.currency || "INR"
        );
    });

    // -----------------------------------------------------------------------
    // Profile, Account Settings, Notifications & Global Search
    // -----------------------------------------------------------------------
    document.querySelector("#edit-profile-btn")?.addEventListener("click", () => {
        const displayNameInput = document.querySelector("#settings-display-name");
        displayNameInput.scrollIntoView({ behavior: "smooth", block: "center" });
        displayNameInput.focus();
    });

    const accountSettingsForm = document.querySelector("#account-settings-form");
    accountSettingsForm?.addEventListener("submit", async event => {
        event.preventDefault();
        clearFormErrors(accountSettingsForm);

        const nameInput = document.querySelector("#settings-display-name");
        const emailInput = document.querySelector("#settings-email");
        const currencySelect = document.querySelector("#settings-currency");
        const notifyExpense = document.querySelector("#notify-new-expense");
        const notifySettlement = document.querySelector("#notify-settlement");

        let valid = true;
        if (nameInput.value.trim().length < 2) {
            setFieldError(nameInput, document.querySelector("#settings-name-error"), "Enter at least 2 characters.");
            valid = false;
        }
        if (!isValidEmail(emailInput.value)) {
            setFieldError(emailInput, document.querySelector("#settings-email-error"), "Enter a valid email address.");
            valid = false;
        }
        if (!valid) return;

        try {
            await api.updateProfile({
                name: nameInput.value,
                email: emailInput.value,
                currency: currencySelect.value,
                notifyNewExpense: notifyExpense.checked,
                notifySettlement: notifySettlement.checked
            });
            await refreshSnapshot();
            showToast("Profile and account settings saved.", "success");
        } catch (err) {
            setFieldError(emailInput, document.querySelector("#settings-email-error"), err.message);
        }
    });

    notificationsBtn?.addEventListener("click", () => {
        const opening = notificationsDropdown.hidden;
        notificationsDropdown.hidden = !opening;
        notificationsBtn.setAttribute("aria-expanded", String(opening));
    });

    document.querySelector("#mark-notifications-read-btn")?.addEventListener("click", async () => {
        try {
            await api.markAllNotificationsRead();
            await refreshSnapshot();
            showToast("All notifications marked as read.", "info");
        } catch (err) {
            if (!err.isNetworkError && err.status !== 401) {
                showToast(err.message, "error");
            }
        }
    });

    document.addEventListener("click", event => {
        if (
            !notificationsDropdown.hidden &&
            !event.target.closest(".notifications-wrapper")
        ) {
            notificationsDropdown.hidden = true;
            notificationsBtn.setAttribute("aria-expanded", "false");
        }
    });

    document.querySelector("#global-search-form")?.addEventListener("submit", event => {
        event.preventDefault();
        renderGlobalSearchResults();
    });

    globalSearchInput?.addEventListener("input", renderGlobalSearchResults);

    document.querySelector("#clear-search-btn")?.addEventListener("click", () => {
        globalSearchInput.value = "";
        renderGlobalSearchResults();
        globalSearchInput.focus();
    });

    // -----------------------------------------------------------------------
    // -----------------------------------------------------------------------
    // Forgot & Reset Password Forms
    // -----------------------------------------------------------------------
    forgotPasswordForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const emailInput = document.querySelector("#forgot-email");
        const emailErr = document.querySelector("#forgot-email-error");
        const bannerErr = document.querySelector("#forgot-password-error");
        const okEl = document.querySelector("#forgot-password-success");
        const submitBtn = document.querySelector("#forgot-submit-btn");

        const email = (emailInput?.value || "").trim().toLowerCase();
        setFieldError(emailErr, emailInput, "");
        setFormBannerError(bannerErr, "");
        if (okEl) {
            okEl.hidden = true;
            okEl.textContent = "";
        }

        if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
            setFieldError(emailErr, emailInput, "Please enter a valid email address.");
            return;
        }

        if (submitBtn) submitBtn.disabled = true;
        try {
            const res = await apiRequest("/auth/forgot-password", {
                method: "POST",
                body: { email },
                handle401: false
            });
            if (okEl) {
                okEl.textContent =
                    res?.message ||
                    "If an account exists for that email, we've sent a password reset link.";
                okEl.hidden = false;
            }
            forgotPasswordForm.reset();
        } catch (err) {
            setFormBannerError(bannerErr, err.message || "Could not process request.");
        } finally {
            if (submitBtn) submitBtn.disabled = false;
        }
    });

    resetPasswordForm?.addEventListener("submit", async event => {
        event.preventDefault();
        const pwInput = document.querySelector("#reset-new-password");
        const confirmInput = document.querySelector("#reset-confirm-password");
        const pwErr = document.querySelector("#reset-new-password-error");
        const confirmErr = document.querySelector("#reset-confirm-password-error");
        const bannerErr = document.querySelector("#reset-password-error");
        const okEl = document.querySelector("#reset-password-success");
        const submitBtn = document.querySelector("#reset-submit-btn");

        const password = pwInput?.value || "";
        const confirm = confirmInput?.value || "";
        setFieldError(pwErr, pwInput, "");
        setFieldError(confirmErr, confirmInput, "");
        setFormBannerError(bannerErr, "");
        if (okEl) {
            okEl.hidden = true;
            okEl.textContent = "";
        }

        if (!pendingResetToken) {
            setFormBannerError(bannerErr, "Missing reset token. Please request a new reset link.");
            return;
        }
        if (password.length < 8) {
            setFieldError(pwErr, pwInput, "Password must be at least 8 characters.");
            return;
        }
        if (password !== confirm) {
            setFieldError(confirmErr, confirmInput, "Passwords do not match.");
            return;
        }

        if (submitBtn) submitBtn.disabled = true;
        try {
            const res = await apiRequest("/auth/reset-password", {
                method: "POST",
                body: { token: pendingResetToken, password },
                handle401: false
            });
            pendingResetToken = "";
            if (okEl) {
                okEl.textContent = res?.message || "Password updated. You can now log in.";
                okEl.hidden = false;
            }
            resetPasswordForm.reset();
            showToast("Password reset successful. Please log in.", "success");
        } catch (err) {
            setFormBannerError(bannerErr, err.message || "Could not reset password.");
        } finally {
            if (submitBtn) submitBtn.disabled = false;
        }
    });

    // Initialize App on Load (Session Restore + Initial Route)
    // -----------------------------------------------------------------------
    handleRouteChange({ moveFocus: false });
});
