import XCTest
final class LaunchTests:XCTestCase {
    func testNativeLaunchAndFictionalDemo() throws {
        continueAfterFailure=false
        // Only our dedicated simulator: dismiss Safari's first-launch notice
        // left by the previously reproduced external-navigation bug.
        let safari=XCUIApplication(bundleIdentifier:"com.apple.mobilesafari")
        let springboard=XCUIApplication(bundleIdentifier:"com.apple.springboard")
        for surface in [safari,springboard] {
            let button=surface.buttons["Продолжить"]
            if button.waitForExistence(timeout:2),button.isHittable{button.tap()}
        }
        let app=XCUIApplication();app.launch()
        let login=app.webViews.textFields.firstMatch
        XCTAssertTrue(login.waitForExistence(timeout:25),"Login must render inside the native WKWebView")
        let screenshot=XCTAttachment(screenshot:app.screenshot());screenshot.name="Kompoza native login";screenshot.lifetime = .keepAlways;add(screenshot)
        let demo=app.webViews.links["Попробовать демо"]
        XCTAssertTrue(demo.waitForExistence(timeout:10));demo.tap()
        let username=app.webViews.textFields.firstMatch
        XCTAssertTrue(username.waitForExistence(timeout:15));username.tap();username.typeText("demo.owner")
        let password=app.webViews.secureTextFields.firstMatch;password.tap();password.typeText("DemoKompoza2026")
        app.webViews.buttons["Войти"].tap()
        let notifications=app.webViews.buttons["Уведомления"]
        XCTAssertTrue(notifications.waitForExistence(timeout:25),"Demo login must complete in the app")
        notifications.tap()
        XCTAssertTrue(app.webViews.staticTexts["В демо доступны только уведомления внутри системы."].waitForExistence(timeout:10))
        let result=XCTAttachment(screenshot:app.screenshot());result.name="Kompoza native demo notifications";result.lifetime = .keepAlways;add(result)
    }
}
