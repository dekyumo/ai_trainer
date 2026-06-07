/** Sliding-window context trimmer: keep only the last `maxUserTurns` user turns. */
export function trimContext(maxUserTurns = 10) {
    return async (messages) => {
        let userCount = 0;
        for (let i = messages.length - 1; i >= 0; i--) {
            const m = messages[i];
            if ("role" in m && m.role === "user") {
                if (++userCount > maxUserTurns)
                    return messages.slice(i + 1);
            }
        }
        return messages;
    };
}
