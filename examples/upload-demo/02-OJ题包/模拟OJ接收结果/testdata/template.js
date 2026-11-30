process.nextTick(() => {
    const args = JSON.parse("[" + require("fs").readFileSync(0, "utf8") + "]");
    console.log(JSON.stringify(longestStable(...args)));
});
