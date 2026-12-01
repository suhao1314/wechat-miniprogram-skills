"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const path = require("node:path");

const pageModule = path.resolve(__dirname, "../pages/signup/index.js");
const serviceModule = path.resolve(__dirname, "../services/signup-service.js");

function bootPage(store, reads = []) {
  let definition;
  global.wx = {
    getStorageSync(key) { reads.push(key); return store.get(key); },
    setStorageSync(key, value) { store.set(key, value); },
    removeStorageSync(key) { store.delete(key); },
    navigateTo() {},
  };
  global.Page = (page) => { definition = page; };
  delete require.cache[pageModule];
  delete require.cache[serviceModule];
  require(pageModule);
  const instance = {
    data: { ...definition.data },
    setData(next) { Object.assign(this.data, next); }
  };
  for (const [name, value] of Object.entries(definition)) {
    if (typeof value === "function") instance[name] = value.bind(instance);
  }
  instance.onLoad?.();
  instance.onShow();
  return instance;
}

test("首次展示只读一次，返回读取最新报名与当前草稿", () => {
  const store = new Map([["signup-demo-draft:lin", "原草稿"]]);
  const reads = [];
  const page = bootPage(store, reads);
  const expectedReads = ["signup-demo-bookings", "signup-demo-draft:lin"];
  assert.deepEqual(reads, expectedReads);
  assert.equal(page.data.note, "原草稿");
  assert.equal(page.data.bookingCount, 0);

  page.onHide?.();
  store.set("signup-demo-bookings", { qiao: { userId: "qiao" } });
  store.set("signup-demo-draft:lin", "外部写入的新草稿");
  reads.length = 0;
  page.onShow();
  assert.deepEqual(reads, expectedReads);
  assert.equal(page.data.note, "外部写入的新草稿");
  assert.equal(page.data.bookingCount, 1);
});

test("页面输入自动保存，重建后只恢复原身份草稿", () => {
  const store = new Map();
  const first = bootPage(store);
  first.updateNote({ detail: { value: "半填内容" } });
  const rebuilt = bootPage(store);
  assert.equal(rebuilt.data.note, "半填内容");
  rebuilt.chooseUser({ currentTarget: { dataset: { user: "qiao" } } });
  assert.equal(rebuilt.data.note, "");
  rebuilt.chooseUser({ currentTarget: { dataset: { user: "lin" } } });
  assert.equal(rebuilt.data.note, "半填内容");
});

test("成功只清除当前身份草稿，失败保留输入", () => {
  const store = new Map();
  const page = bootPage(store);
  page.updateNote({ detail: { value: "林的备注" } });
  page.chooseUser({ currentTarget: { dataset: { user: "qiao" } } });
  page.updateNote({ detail: { value: "乔的备注" } });
  page.simulateFailure();
  page.submit();
  assert.equal(page.data.note, "乔的备注");
  assert.match(page.data.status, /网络异常/);
  page.submit();
  assert.equal(page.data.note, "");
  page.chooseUser({ currentTarget: { dataset: { user: "lin" } } });
  assert.equal(page.data.note, "林的备注");
});

test("逐字输入和重新进入都保留空格与换行", () => {
  const store = new Map();
  const first = bootPage(store);
  const note = "  带望远镜  \n第二行 ";
  first.updateNote({ detail: { value: note } });
  assert.equal(first.data.note, note);
  assert.equal(bootPage(store).data.note, note);
});
