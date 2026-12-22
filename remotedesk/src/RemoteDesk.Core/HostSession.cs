namespace RemoteDesk.Core;

/// <summary>States the Host screen can be in.</summary>
public enum HostState
{
    Stopped,
    Starting,
    Listening,
    Active,
    Stopping,
    Failed,
}

/// <summary>Things that can happen to a Host session.</summary>
public enum HostEvent
{
    Start,
    ListenerReady,

    /// <summary>The last allowed Viewer left; the Host is still listening.</summary>
    AllViewersLeft,

    Stop,
    ListenerStopped,

    /// <summary>Starting the listener failed.</summary>
    StartFailed,

    /// <summary>A failure while listening or while a Viewer is connected.</summary>
    RuntimeFailed,

    /// <summary>The connection to every Viewer was lost.</summary>
    ConnectionLost,

    /// <summary>Clean up after a failure; returns to <see cref="HostState.Stopped"/>.</summary>
    Reset,
}

/// <summary>
/// Host session state machine. It holds no sockets, UI or Windows types; it only
/// decides which transitions are allowed and enforces the two-Viewer and
/// one-controller limits.
/// </summary>
public sealed class HostSession : ISessionStateMachine<HostState, HostEvent>
{
    private readonly ViewerRegistry _viewers = new();

    public HostState State { get; private set; } = HostState.Stopped;

    public IReadOnlyList<string> Viewers => _viewers.Viewers;

    public string? Controller => _viewers.Controller;

    /// <summary>Applies an event that carries no Viewer identity.</summary>
    public TransitionResult Apply(HostEvent @event)
    {
        var next = Next(State, @event);
        if (next is null)
        {
            return TransitionResult.Rejected;
        }

        Enter(@event, next.Value);
        return TransitionResult.Allowed;
    }

    /// <summary>A Viewer joined. Allowed while listening or already active, below the Viewer limit.</summary>
    public TransitionResult ViewerConnected(string viewerId)
    {
        if (State is not (HostState.Listening or HostState.Active)
            || _viewers.Connect(viewerId) != TransitionResult.Allowed)
        {
            return TransitionResult.Rejected;
        }

        State = HostState.Active;
        return TransitionResult.Allowed;
    }

    /// <summary>A Viewer left; if it controlled the Host, control ends too.</summary>
    public TransitionResult ViewerDisconnected(string viewerId)
    {
        if (State != HostState.Active || _viewers.Disconnect(viewerId) != TransitionResult.Allowed)
        {
            return TransitionResult.Rejected;
        }

        if (_viewers.Viewers.Count == 0)
        {
            State = HostState.Listening;
        }

        return TransitionResult.Allowed;
    }

    /// <summary>Grants control to a connected Viewer; only one controller at a time.</summary>
    public TransitionResult GrantControl(string viewerId)
    {
        if (State != HostState.Active)
        {
            return TransitionResult.Rejected;
        }

        return _viewers.GrantControl(viewerId);
    }

    /// <summary>Host action: revoke the current controller.</summary>
    public TransitionResult RevokeControl()
    {
        if (State != HostState.Active)
        {
            return TransitionResult.Rejected;
        }

        return _viewers.EndControl();
    }

    /// <summary>Viewer action: give up control.</summary>
    public TransitionResult ReleaseControl(string viewerId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(viewerId);
        if (State != HostState.Active || _viewers.Controller != viewerId)
        {
            return TransitionResult.Rejected;
        }

        return _viewers.EndControl();
    }

    private static HostState? Next(HostState state, HostEvent @event) => (state, @event) switch
    {
        (HostState.Stopped, HostEvent.Start) => HostState.Starting,
        (HostState.Starting, HostEvent.ListenerReady) => HostState.Listening,
        (HostState.Starting, HostEvent.StartFailed) => HostState.Failed,
        (HostState.Listening, HostEvent.Stop) => HostState.Stopping,
        (HostState.Listening, HostEvent.RuntimeFailed) => HostState.Failed,
        (HostState.Active, HostEvent.AllViewersLeft) => HostState.Listening,
        (HostState.Active, HostEvent.Stop) => HostState.Stopping,
        (HostState.Active, HostEvent.RuntimeFailed) => HostState.Failed,
        (HostState.Active, HostEvent.ConnectionLost) => HostState.Listening,
        (HostState.Stopping, HostEvent.ListenerStopped) => HostState.Stopped,
        (HostState.Failed, HostEvent.Reset) => HostState.Stopped,
        _ => null,
    };

    private void Enter(HostEvent @event, HostState next)
    {
        // Losing the connection or failing always ends control and drops Viewers.
        if (@event is HostEvent.ConnectionLost or HostEvent.RuntimeFailed or HostEvent.StartFailed)
        {
            _viewers.EndControl();
            if (@event == HostEvent.ConnectionLost)
            {
                foreach (var viewer in _viewers.Viewers.ToList())
                {
                    _viewers.Disconnect(viewer);
                }
            }
        }

        if (@event is HostEvent.Stop or HostEvent.Reset or HostEvent.StartFailed)
        {
            _viewers.EndControl();
        }

        State = next;
    }
}
