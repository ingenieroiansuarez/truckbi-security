import { describe, expect, it } from "vitest";
import { releaseBox, reserveBox, type FigureBox } from "../../src/lib/figure-box";

function fakeBox(width: number, height: number): FigureBox & { measured: number } {
  const box = {
    measured: 0,
    style: { minWidth: "", minHeight: "" },
    dataset: {} as Record<string, string | undefined>,
    getBoundingClientRect() {
      box.measured += 1;
      return { width, height };
    },
  };
  return box;
}

describe("reserveBox y releaseBox", () => {
  it("fija el ancho y el alto de la cifra final mientras cuenta y los quita al terminar", () => {
    const box = fakeBox(605.5, 139.8);
    reserveBox(box);
    expect(box.style).toEqual({ minWidth: "605.5px", minHeight: "139.8px" });
    expect(box.dataset["counting"]).toBe("1");
    releaseBox(box);
    expect(box.style).toEqual({ minWidth: "", minHeight: "" });
    expect("counting" in box.dataset).toBe(false);
  });

  it("en una cifra de rango mide una sola vez y suelta solo cuando terminan las dos cuentas", () => {
    const box = fakeBox(300, 70);
    reserveBox(box);
    reserveBox(box);
    expect(box.measured).toBe(1);
    expect(box.dataset["counting"]).toBe("2");
    releaseBox(box);
    expect(box.style).toEqual({ minWidth: "300px", minHeight: "70px" });
    expect(box.dataset["counting"]).toBe("1");
    releaseBox(box);
    expect(box.style).toEqual({ minWidth: "", minHeight: "" });
    expect("counting" in box.dataset).toBe(false);
  });

  it("al volver a contar después de soltar mide de nuevo", () => {
    const box = fakeBox(10, 20);
    reserveBox(box);
    releaseBox(box);
    reserveBox(box);
    expect(box.measured).toBe(2);
    expect(box.dataset["counting"]).toBe("1");
  });

  it("soltar una caja que no cuenta la deja limpia", () => {
    const box = fakeBox(1, 1);
    box.style.minWidth = "5px";
    releaseBox(box);
    expect(box.style).toEqual({ minWidth: "", minHeight: "" });
    expect("counting" in box.dataset).toBe(false);
  });
});
