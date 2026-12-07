import QtQuick 2.15
Item {
    width: 100
    height: 100
    objectName: "call_target"

    function echo(value: string): string { return value; }
    function looseEcho(value) { return value; }
    function noArg(): string { return "typed result"; }
    function add(a: int, b: int): int { return a + b; }
    function ratio(a: real, b: real): real { return a / b; }
    function flip(flag: bool): bool { return !flag; }
}
