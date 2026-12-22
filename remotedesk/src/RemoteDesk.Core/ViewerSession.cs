namespace RemoteDesk.Core;

/// <summary>States the Viewer screen can be in.</summary>
public enum ViewerState
{
    Disconnected,
    Connecting,
    Authenticating,
    ViewOnly,
    ControlPending,
    Controlling,
    Disconnecting,
    Failed,
}

/// <summary>Things that can happen to a Viewer session.</summary>
public enum ViewerEvent
{
    Connect,
    Connected,

    /// <summary>The Host accepted the connection and the pairing check passed.</summary>
    Authenticated,

    Disconnect,
    Disconnected,

    /// <summary>The request for control was sent to the Host.</summary>
    RequestControl,

    /// <summary>The Host approved the request.</summary>
    ControlGranted,

    /// <summary>The Host denied the request, or it was cancelled before approval.</summary>
    ControlDenied,

    /// <summary>The Viewer gives up control (or cancels a pending request).</summary>
    ReleaseControl,

    /// <summary>The Host revoked control.</summary>
    ControlRevoked,

    /// <summary>Any failure while connecting, authenticating or connected.</summary>
    Failed,

    /// <summary>The connection was lost while the Viewer was not disconnecting.</summary>
    ConnectionLost,

    /// <summary>Clean up after a failure or a disconnect; returns to <see cref="ViewerState.Disconnected"/>.</summary>
    Reset,
}

/// <summary>
/// Viewer session state machine. It holds no sockets, UI or Windows types.
/// A lost connection always ends control; a failed connection always ends control.
/// </summary>
public sealed class ViewerSession : ISessionStateMachine<ViewerState, ViewerEvent>
{
    public ViewerState State { get; private set; } = ViewerState.Disconnected;

    public TransitionResult Apply(ViewerEvent @event)
    {
        var next = Next(State, @event);
        if (next is null)
        {
            return TransitionResult.Rejected;
        }

        State = next.Value;
        return TransitionResult.Allowed;
    }

    private static ViewerState? Next(ViewerState state, ViewerEvent @event) => (state, @event) switch
    {
        (ViewerState.Disconnected, ViewerEvent.Connect) => ViewerState.Connecting,
        (ViewerState.Connecting, ViewerEvent.Connected) => ViewerState.Authenticating,
        (ViewerState.Connecting, ViewerEvent.Disconnect) => ViewerState.Disconnecting,
        (ViewerState.Connecting, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.Connecting, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.Authenticating, ViewerEvent.Authenticated) => ViewerState.ViewOnly,
        (ViewerState.Authenticating, ViewerEvent.Disconnect) => ViewerState.Disconnecting,
        (ViewerState.Authenticating, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.Authenticating, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.ViewOnly, ViewerEvent.RequestControl) => ViewerState.ControlPending,
        (ViewerState.ViewOnly, ViewerEvent.Disconnect) => ViewerState.Disconnecting,
        (ViewerState.ViewOnly, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.ViewOnly, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.ControlPending, ViewerEvent.ControlGranted) => ViewerState.Controlling,
        (ViewerState.ControlPending, ViewerEvent.ControlDenied) => ViewerState.ViewOnly,
        (ViewerState.ControlPending, ViewerEvent.ReleaseControl) => ViewerState.ViewOnly,
        (ViewerState.ControlPending, ViewerEvent.Disconnect) => ViewerState.Disconnecting,
        (ViewerState.ControlPending, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.ControlPending, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.Controlling, ViewerEvent.ReleaseControl) => ViewerState.ViewOnly,
        (ViewerState.Controlling, ViewerEvent.ControlRevoked) => ViewerState.ViewOnly,
        (ViewerState.Controlling, ViewerEvent.Disconnect) => ViewerState.Disconnecting,
        (ViewerState.Controlling, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.Controlling, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.Disconnecting, ViewerEvent.Disconnected) => ViewerState.Disconnected,
        (ViewerState.Disconnecting, ViewerEvent.Failed) => ViewerState.Failed,
        (ViewerState.Disconnecting, ViewerEvent.ConnectionLost) => ViewerState.Disconnected,
        (ViewerState.Failed, ViewerEvent.Reset) => ViewerState.Disconnected,
        _ => null,
    };
}
