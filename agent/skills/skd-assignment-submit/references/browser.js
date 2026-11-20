/* Copy these functions into the selected cua_repl browser session. No network or filesystem API here. */
function assignmentTarget(plan, url) {
  const actual = new URL(url);
  const target = new URL(plan.url);
  if (actual.protocol !== "https:" || actual.username || actual.password || actual.hash) return false;
  if (plan.platform === "blackboard") {
    return actual.origin === target.origin &&
      /^\/webapps\/assignment\/uploadAssignment(?:\.do)?\/?$/i.test(actual.pathname) &&
      ["course_id", "content_id"].every(key =>
        actual.searchParams.getAll(key).length === 1 &&
        actual.searchParams.get(key) === target.searchParams.get(key));
  }
  if (plan.platform === "gradescope") {
    return ["gradescope.com", "www.gradescope.com"].includes(actual.hostname) &&
      !actual.port && !actual.search &&
      ([target.pathname, target.pathname + "/submissions", target.pathname + "/submissions/new"].includes(
        actual.pathname.replace(/\/$/, "")) || new RegExp("^" + target.pathname + "/submissions/\\d+/?$").test(actual.pathname));
  }
  return actual.origin === target.origin && actual.pathname.replace(/\/$/, "") === target.pathname &&
    actual.searchParams.getAll("tid").length <= 1 &&
    actual.searchParams.get("tid") === target.searchParams.get("tid");
}

function assignmentBrowser(tab, plan) {
  if (plan.status !== "ready_for_browser") throw new Error("Run the reviewed local start command first");
  const attachLabels = {
    blackboard: ["浏览我的电脑", "Browse My Computer", "Browse Local Files", "Upload Files"],
    gradescope: ["Select PDF", "Choose Files", "Select Files", "选择 PDF", "选择文件"],
    hydro: ["Choose File", "Browse", "选择文件"],
  }[plan.platform];
  const sendLabels = {
    blackboard: ["提交", "Submit"],
    gradescope: plan.kind === "pdf" ? ["Upload PDF", "上传 PDF"] : ["Upload", "上传"],
    hydro: ["Submit", "提交"],
  }[plan.platform];

  async function control(role, text, labels) {
    if (!labels.includes(text)) throw new Error("Not a supported control for this step");
    const locator = tab.playwright.getByRole(role, {name: text, exact: true});
    if (await locator.count() !== 1) throw new Error("Control is not unique on the current page");
    return locator;
  }
  async function ensureTarget() {
    if (!assignmentTarget(plan, await tab.url())) throw new Error("Browser left the reviewed assignment");
  }

  let chosen = false, sent = false, pagesSent = false;
  return {
    async chooseFiles(role, visibleName, language) {
      if (chosen || sent) throw new Error("Do not choose the files again");
      await ensureTarget();
      if (plan.platform === "hydro" && language !== plan.language) throw new Error("Verify the displayed language first");
      const pick = await control(role, visibleName, attachLabels);
      chosen = true;
      const [chooser] = await Promise.all([tab.playwright.waitForEvent("filechooser", {timeout: 10000}), pick.click()]);
      const paths = plan.files.map(item => item.path);
      if (paths.length > 1 && !(await chooser.isMultiple())) {
        throw new Error("This picker takes one file; check the official UI without blind retries");
      }
      await chooser.setFiles(paths.length === 1 ? paths[0] : paths);
    },
    async send(role, visibleName) {
      if (!chosen || sent) throw new Error("Send the reviewed attachment set only once");
      await ensureTarget();
      const locator = await control(role, visibleName, sendLabels);
      const snapshot = await tab.playwright.domSnapshot();
      if (!plan.files.every(item => snapshot.includes(item.path.split(/[\\/]/).at(-1)))) {
        throw new Error("The page does not show all reviewed filenames");
      }
      sent = true;
      await locator.click();
    },
    async submitMappedPDF(role, visibleName, mappingConfirmed) {
      if (plan.platform !== "gradescope" || plan.kind !== "pdf" || !sent || pagesSent || !mappingConfirmed) {
        throw new Error("This step requires the reviewed question-page mapping");
      }
      await ensureTarget();
      const snapshot = await tab.playwright.domSnapshot();
      if (!/assign pages|select pages|question.*page|分配页码|题目.*页面/is.test(snapshot)) {
        throw new Error("No question-page mapping step was observed");
      }
      const locator = await control(role, visibleName, ["Submit", "提交"]);
      pagesSent = true;
      await locator.click();
    },
  };
}
if (typeof module !== "undefined") module.exports = {assignmentTarget, assignmentBrowser};
