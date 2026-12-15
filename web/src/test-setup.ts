import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";

// The default wait is one second, which the first test in a file overran in 5
// of 12 runs on a loaded machine (2026-12-15), always on its first render and
// never with a wrong answer. A test that passes sooner is not slowed.
configure({ asyncUtilTimeout: 4000 });

// jsdom has no layout and logs an error for scrollTo. The stub answers as
// current Chrome does, with a promise: an effect that returned it as its
// cleanup took down the screen after Past decisions (2026-12-15), and a stub
// returning nothing would have hidden that.
window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo;
