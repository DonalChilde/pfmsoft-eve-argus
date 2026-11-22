(() => {
    const textOrder = new Intl.Collator(undefined, { sensitivity: "base" });

    // Compare fixed-point strings without losing Decimal precision to Number.
    function compareNumbers(left, right) {
        const leftNegative = left.startsWith("-") && /[1-9]/.test(left);
        const rightNegative = right.startsWith("-") && /[1-9]/.test(right);
        if (leftNegative !== rightNegative) return leftNegative ? -1 : 1;
        const [leftWhole, leftFraction = ""] = left.replace(/^-/, "").split(".");
        const [rightWhole, rightFraction = ""] = right.replace(/^-/, "").split(".");
        const places = Math.max(leftFraction.length, rightFraction.length);
        const leftTail = leftFraction.padEnd(places, "0");
        const rightTail = rightFraction.padEnd(places, "0");
        const result = leftWhole.length - rightWhole.length
            || (leftWhole < rightWhole ? -1 : leftWhole > rightWhole ? 1 : 0)
            || (leftTail < rightTail ? -1 : leftTail > rightTail ? 1 : 0);
        return leftNegative ? -result : result;
    }

    for (const table of document.querySelectorAll("table")) {
        const body = table.tBodies[0];
        const rows = Array.from(body.rows);
        const headings = Array.from(table.tHead.rows[0].cells);
        headings.forEach((heading, column) => {
            const button = heading.querySelector(".sort-button");
            button.disabled = false;
            button.title = "Sort ascending; click again to sort descending";
            button.addEventListener("click", () => {
                const ascending = heading.getAttribute("aria-sort") !== "ascending";
                const sorted = rows.slice().sort((left, right) => {
                    const a = left.cells[column].dataset;
                    const b = right.cells[column].dataset;
                    if (a.sortKind === "missing" || b.sortKind === "missing") {
                        return a.sortKind === b.sortKind ? 0
                            : a.sortKind === "missing" ? 1 : -1;
                    }
                    const result = a.sortKind === "number" && b.sortKind === "number"
                        ? compareNumbers(a.sortValue, b.sortValue)
                        : textOrder.compare(a.sortValue, b.sortValue);
                    return ascending ? result : -result;
                });
                for (const row of sorted) body.appendChild(row);
                for (const other of headings) other.setAttribute("aria-sort", "none");
                heading.setAttribute("aria-sort", ascending ? "ascending" : "descending");
                button.title = ascending ? "Sort descending" : "Sort ascending";
            });
        });
    }
})();
