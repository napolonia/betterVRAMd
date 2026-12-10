"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {preferredNewChatModel} = require("../vramd/web/model-selection.js");

test("new chat prefers an awake worker over a sleeping active worker", () => {
  assert.equal(preferredNewChatModel({
    active_model: "sleeping-model",
    default_model: "default-model",
    workers: {
      "sleeping-model": {running: true, sleeping: true},
      "awake-model": {running: true, sleeping: false},
    },
  }), "awake-model");
});

test("new chat prefers its active retained worker when it is asleep", () => {
  assert.equal(preferredNewChatModel({
    active_model: "retained-model",
    default_model: "default-model",
    workers: {
      "retained-model": {running: true, sleeping: true},
      "other-retained-model": {running: true, sleeping: true},
    },
  }), "retained-model");
});

test("new chat falls back to another retained worker before the registered default", () => {
  assert.equal(preferredNewChatModel({
    default_model: "default-model",
    workers: {
      "retained-model": {running: true, sleeping: true},
      "unloaded-model": {running: false, sleeping: false},
    },
  }), "retained-model");
});

test("new chat uses the registered default when no worker is resident", () => {
  assert.equal(preferredNewChatModel({
    default_model: "default-model",
    workers: {
      "unloaded-model": {running: false, sleeping: false},
    },
  }), "default-model");
});

test("new chat supports older status payloads without per-worker details", () => {
  assert.equal(preferredNewChatModel({
    active_model: "active-model",
    worker_running: true,
    model_state: "running",
  }), "active-model");
  assert.equal(preferredNewChatModel({
    active_model: "sleeping-model",
    worker_running: true,
    model_state: "sleeping",
    default_model: "default-model",
  }), "default-model");
});
