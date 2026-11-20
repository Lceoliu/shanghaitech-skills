const assert = require("node:assert/strict");
const {test} = require("node:test");
const {assignmentTarget, assignmentBrowser} = require("../agent/skills/skd-assignment-submit/references/browser.js");

const base = "https://www.gradescope.com/courses/10/assignments/20";
const plan = {status:"ready_for_browser", platform:"gradescope", kind:"pdf", url:base, files:[{path:"D:/fixture/a.pdf"}]};

test("one reviewed Gradescope file transfer and one mapped final click", async () => {
  const events = [];
  let page = base, snapshot = "a.pdf";
  const tab = {url:async()=>page, playwright:{
    getByRole:(_role,opts)=>({count:async()=>1,click:async()=>events.push(opts.name)}),
    waitForEvent:async(event)=>{assert.equal(event,"filechooser");return {setFiles:async files=>events.push(files)};},
    domSnapshot:async()=>snapshot
  }};
  const flow = assignmentBrowser(tab, plan);
  assert.throws(()=>assignmentBrowser(tab,{...plan,status:"prepared"}));
  await assert.rejects(()=>flow.send("button","Upload PDF"));
  page=base.replace("/20","/21");
  await assert.rejects(()=>flow.chooseFiles("button","Select PDF"));
  page=base;
  await flow.chooseFiles("button","Select PDF");
  await flow.send("button","Upload PDF");
  await assert.rejects(()=>flow.send("button","Upload PDF"));
  snapshot="Assign Pages";
  await flow.submitMappedPDF("button","Submit",true);
  await assert.rejects(()=>flow.submitMappedPDF("button","Submit",true));
  assert.deepEqual(events,["Select PDF","D:/fixture/a.pdf","Upload PDF","Submit"]);
  assert.equal(assignmentTarget(plan,base+"/submissions/123"),true);
  assert.equal(assignmentTarget(plan,base+"/submissions/123?x=test"),false);
});
