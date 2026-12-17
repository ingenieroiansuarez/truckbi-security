import { test } from "@playwright/test";
test("presupuesto", async ({}, info) => { console.log("antes", info.timeout); test.slow(); console.log("después", info.timeout); });
