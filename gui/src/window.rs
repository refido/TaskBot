//! Whether the owner could see the window since the last frame.
//!
//! Windows sends a hidden window no paint, so no frame runs while it is hidden, and the
//! first frame after it is shown again looks like any other. Numbers that were on screen
//! before must be gone in that frame. TaskBot therefore listens to the messages of its own
//! window. They arrive in order on the window's thread, so a window that leaves for one
//! moment is noticed too. The window also draws once more right then: its picture and its
//! accessibility tree have no numbers left when it comes back.

#[cfg(windows)]
mod platform {
    use std::{cell::Cell, ptr};

    use raw_window_handle::{HasWindowHandle, RawWindowHandle};
    use windows_sys::Win32::{
        Foundation::{HWND, LPARAM, LRESULT, WPARAM},
        UI::WindowsAndMessaging::{
            CWPRETSTRUCT, CallNextHookEx, GetWindowThreadProcessId, HC_ACTION, HHOOK, IsIconic,
            IsWindowVisible, SIZE_MINIMIZED, SendMessageW, SetWindowsHookExW, UnhookWindowsHookEx,
            WH_CALLWNDPROCRET, WM_NULL, WM_PAINT, WM_SHOWWINDOW, WM_SIZE, WM_WINDOWPOSCHANGED,
        },
    };

    thread_local! {
        /// The watched window of this thread, or 0.
        static WINDOW: Cell<isize> = const { Cell::new(0) };
        static HEARD: Cell<bool> = const { Cell::new(false) };
        static LEFT: Cell<bool> = const { Cell::new(false) };
    }

    pub struct Watch {
        window: Option<isize>,
        /// Null when the window cannot be watched.
        hook: HHOOK,
    }

    fn in_view(window: isize) -> bool {
        let window = window as HWND;
        // SAFETY: both calls only read the state of a window, and accept a handle that is no
        // longer valid.
        unsafe { IsWindowVisible(window) != 0 && IsIconic(window) == 0 }
    }

    /// Windows calls this after the window has handled a message that was sent to it.
    unsafe extern "system" fn after_message(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
        if code == HC_ACTION as i32 {
            // SAFETY: with this code Windows passes a `CWPRETSTRUCT` that is valid for the call.
            let done = unsafe { &*(lparam as *const CWPRETSTRUCT) };
            if done.hwnd as isize == WINDOW.get() {
                let leaves = match done.message {
                    WM_NULL => {
                        HEARD.set(true);
                        false
                    }
                    // These two say so themselves, also when the window is back by now.
                    WM_SHOWWINDOW => done.wParam == 0,
                    WM_SIZE => done.wParam == SIZE_MINIMIZED as usize,
                    WM_WINDOWPOSCHANGED => !in_view(done.hwnd as isize),
                    _ => false,
                };
                if leaves {
                    LEFT.set(true);
                    // Windows would not ask a hidden window to draw. In the middle of a frame
                    // the event loop keeps this for the next one.
                    // SAFETY: the window is alive, and this is its own thread.
                    unsafe { SendMessageW(done.hwnd, WM_PAINT, 0, 0) };
                }
            }
        }
        // SAFETY: the values are passed on as they came.
        unsafe { CallNextHookEx(ptr::null_mut(), code, wparam, lparam) }
    }

    impl Watch {
        /// Call it on the thread of the window.
        pub fn start(owner: &impl HasWindowHandle) -> Self {
            Self::of(match owner.window_handle().map(|handle| handle.as_raw()) {
                Ok(RawWindowHandle::Win32(window)) => Some(window.hwnd.get()),
                _ => None,
            })
        }

        fn of(window: Option<isize>) -> Self {
            let mut watch = Self {
                window,
                hook: ptr::null_mut(),
            };
            let Some(handle) = window else { return watch };
            // SAFETY: a handle that is not valid gives thread 0.
            let thread = unsafe { GetWindowThreadProcessId(handle as HWND, ptr::null_mut()) };
            // Thread 0 would mean every thread of the desktop.
            if thread == 0 {
                return watch;
            }
            WINDOW.set(handle);
            HEARD.set(false);
            LEFT.set(false);
            // SAFETY: the function is part of this program and lives as long as it does.
            watch.hook = unsafe {
                SetWindowsHookExW(
                    WH_CALLWNDPROCRET,
                    Some(after_message),
                    ptr::null_mut(),
                    thread,
                )
            };
            if !watch.hook.is_null() {
                // A message that does nothing proves that messages are heard.
                // SAFETY: the window is alive, and this is its own thread.
                unsafe { SendMessageW(handle as HWND, WM_NULL, 0, 0) };
                if !HEARD.get() {
                    watch.stop();
                }
            }
            watch
        }

        fn stop(&mut self) {
            if !self.hook.is_null() {
                // SAFETY: this hook is ours, and it is removed once.
                unsafe { UnhookWindowsHookEx(self.hook) };
                self.hook = ptr::null_mut();
                WINDOW.set(0);
            }
        }

        /// False when nothing would tell that the window was hidden for a moment.
        pub fn works(&self) -> bool {
            !self.hook.is_null()
        }

        /// The window is in view now.
        pub fn in_view(&self) -> bool {
            self.window.is_none_or(in_view)
        }

        /// True once after the window was hidden or minimized since the last call.
        pub fn take_left(&self) -> bool {
            LEFT.take()
        }
    }

    impl Drop for Watch {
        fn drop(&mut self) {
            self.stop();
        }
    }

    #[cfg(test)]
    mod tests {
        use std::cell::RefCell;

        use windows_sys::Win32::UI::WindowsAndMessaging::{
            CreateWindowExW, DefWindowProcW, DestroyWindow, GWLP_WNDPROC, SW_HIDE,
            SW_SHOWMINNOACTIVE, SW_SHOWNOACTIVATE, SWP_HIDEWINDOW, SWP_NOACTIVATE, SWP_NOMOVE,
            SWP_NOSIZE, SWP_NOZORDER, SWP_SHOWWINDOW, SetWindowLongPtrW, SetWindowPos, ShowWindow,
            WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_POPUP,
        };

        use super::*;

        thread_local! {
            /// For each paint: was the window in view, and was it noted that it left?
            static PAINTS: RefCell<Vec<(bool, bool)>> = const { RefCell::new(Vec::new()) };
        }

        unsafe extern "system" fn paints(
            window: HWND,
            message: u32,
            wparam: WPARAM,
            lparam: LPARAM,
        ) -> LRESULT {
            if message == WM_PAINT {
                PAINTS.with_borrow_mut(|all| all.push((in_view(window as isize), LEFT.get())));
            }
            // SAFETY: the values are passed on as they came.
            unsafe { DefWindowProcW(window, message, wparam, lparam) }
        }

        /// A window of a system class, far off screen, that never takes the focus.
        struct Window(HWND);

        impl Window {
            fn new() -> Self {
                let class: Vec<u16> = "STATIC\0".encode_utf16().collect();
                // SAFETY: the window is used and destroyed on this thread only.
                let window = unsafe {
                    CreateWindowExW(
                        WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                        class.as_ptr(),
                        ptr::null(),
                        WS_POPUP,
                        -32000,
                        -32000,
                        8,
                        8,
                        ptr::null_mut(),
                        ptr::null_mut(),
                        ptr::null_mut(),
                        ptr::null(),
                    )
                };
                assert!(!window.is_null());
                // SAFETY: `paints` has the signature Windows expects.
                unsafe { SetWindowLongPtrW(window, GWLP_WNDPROC, paints as *const () as isize) };
                let window = Self(window);
                window.show(SW_SHOWNOACTIVATE);
                window
            }

            fn show(&self, how: i32) {
                // SAFETY: the window is alive.
                unsafe { ShowWindow(self.0, how) };
            }

            fn place(&self, x: i32, flags: u32) {
                let flags = flags | SWP_NOACTIVATE | SWP_NOZORDER;
                // SAFETY: the window is alive.
                assert!(
                    unsafe { SetWindowPos(self.0, ptr::null_mut(), x, -32000, 9, 9, flags) } != 0
                );
            }
        }

        impl Drop for Window {
            fn drop(&mut self) {
                // SAFETY: made on this thread, and destroyed once.
                unsafe { DestroyWindow(self.0) };
            }
        }

        /// Out of view and back at once, with nothing in between.
        fn leaves(away: impl Fn(&Window), back: impl Fn(&Window)) {
            let window = Window::new();
            let watch = Watch::of(Some(window.0 as isize));
            assert!(watch.works() && watch.in_view());
            assert!(!watch.take_left());
            PAINTS.take();

            away(&window);
            assert!(!watch.in_view());
            back(&window);

            assert!(watch.in_view());
            assert!(watch.take_left(), "it left since the last frame");
            assert!(!watch.take_left(), "only once");
            let paints = PAINTS.take();
            assert!(
                paints.contains(&(false, true)),
                "it draws while it is out of view: {paints:?}"
            );
        }

        #[test]
        fn a_window_that_was_hidden_for_one_moment_is_noticed() {
            leaves(|w| w.show(SW_HIDE), |w| w.show(SW_SHOWNOACTIVATE));
        }

        #[test]
        fn a_window_that_was_minimized_for_one_moment_is_noticed() {
            leaves(
                |w| w.show(SW_SHOWMINNOACTIVE),
                |w| w.show(SW_SHOWNOACTIVATE),
            );
        }

        #[test]
        fn a_window_that_was_hidden_by_its_position_call_is_noticed() {
            let stay = SWP_NOMOVE | SWP_NOSIZE;
            leaves(
                |w| w.place(0, stay | SWP_HIDEWINDOW),
                |w| w.place(0, stay | SWP_SHOWWINDOW),
            );
        }

        #[test]
        fn a_window_that_only_moves_or_grows_did_not_leave() {
            let window = Window::new();
            let watch = Watch::of(Some(window.0 as isize));
            window.place(-31000, 0);
            window.show(SW_SHOWNOACTIVATE);
            assert!(!watch.take_left());
        }

        #[test]
        fn a_window_that_cannot_be_watched_says_so() {
            assert!(!Watch::of(None).works());
            let window = Window::new();
            let gone = window.0 as isize;
            drop(window);
            assert!(!Watch::of(Some(gone)).works());
        }

        #[test]
        fn nothing_is_heard_after_the_watch_ends() {
            let window = Window::new();
            drop(Watch::of(Some(window.0 as isize)));
            window.show(SW_HIDE);
            assert!(!LEFT.take());
        }
    }
}

#[cfg(not(windows))]
mod platform {
    pub struct Watch;

    impl Watch {
        pub fn start<T>(_: &T) -> Self {
            Self
        }

        /// Nothing watches the window here, so numbers stay hidden.
        pub fn works(&self) -> bool {
            false
        }

        pub fn in_view(&self) -> bool {
            true
        }

        pub fn take_left(&self) -> bool {
            false
        }
    }
}

pub use platform::Watch;
