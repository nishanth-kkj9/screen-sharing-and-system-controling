using RemoteDesk.Core;

namespace RemoteDesk.Tests;

public class ViewerSessionTests
{
    [Fact]
    public void Starts_disconnected()
    {
        Assert.Equal(ViewerState.Disconnected, new ViewerSession().State);
    }

    [Theory]
    [InlineData(ViewerState.Disconnected, ViewerEvent.Connect, ViewerState.Connecting)]
    [InlineData(ViewerState.Connecting, ViewerEvent.Connected, ViewerState.Authenticating)]
    [InlineData(ViewerState.Connecting, ViewerEvent.Disconnect, ViewerState.Disconnecting)]
    [InlineData(ViewerState.Connecting, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.Connecting, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.Authenticated, ViewerState.ViewOnly)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.Disconnect, ViewerState.Disconnecting)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.RequestControl, ViewerState.ControlPending)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.Disconnect, ViewerState.Disconnecting)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.ControlGranted, ViewerState.Controlling)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.ControlDenied, ViewerState.ViewOnly)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.ReleaseControl, ViewerState.ViewOnly)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.Disconnect, ViewerState.Disconnecting)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.Controlling, ViewerEvent.ReleaseControl, ViewerState.ViewOnly)]
    [InlineData(ViewerState.Controlling, ViewerEvent.ControlRevoked, ViewerState.ViewOnly)]
    [InlineData(ViewerState.Controlling, ViewerEvent.Disconnect, ViewerState.Disconnecting)]
    [InlineData(ViewerState.Controlling, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.Controlling, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.Disconnected, ViewerState.Disconnected)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.Failed, ViewerState.Failed)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.ConnectionLost, ViewerState.Disconnected)]
    [InlineData(ViewerState.Failed, ViewerEvent.Reset, ViewerState.Disconnected)]
    public void Allowed_transitions(ViewerState from, ViewerEvent @event, ViewerState expected)
    {
        var viewer = Reach(from);

        Assert.Equal(TransitionResult.Allowed, viewer.Apply(@event));
        Assert.Equal(expected, viewer.State);
    }

    [Theory]
    [InlineData(ViewerState.Disconnected, ViewerEvent.Connected)]
    [InlineData(ViewerState.Disconnected, ViewerEvent.Authenticated)]
    [InlineData(ViewerState.Disconnected, ViewerEvent.Disconnect)]
    [InlineData(ViewerState.Disconnected, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.Disconnected, ViewerEvent.ConnectionLost)]
    [InlineData(ViewerState.Disconnected, ViewerEvent.Reset)]
    [InlineData(ViewerState.Connecting, ViewerEvent.Authenticated)]
    [InlineData(ViewerState.Connecting, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.ControlGranted)]
    [InlineData(ViewerState.Authenticating, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.ControlGranted)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.ReleaseControl)]
    [InlineData(ViewerState.ViewOnly, ViewerEvent.ControlRevoked)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.ControlPending, ViewerEvent.ControlRevoked)]
    [InlineData(ViewerState.Controlling, ViewerEvent.ControlGranted)]
    [InlineData(ViewerState.Controlling, ViewerEvent.ControlDenied)]
    [InlineData(ViewerState.Controlling, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.Connect)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.RequestControl)]
    [InlineData(ViewerState.Disconnecting, ViewerEvent.ControlGranted)]
    [InlineData(ViewerState.Failed, ViewerEvent.Connect)]
    [InlineData(ViewerState.Failed, ViewerEvent.Disconnected)]
    public void Invalid_transitions_are_rejected_and_do_not_change_state(ViewerState from, ViewerEvent @event)
    {
        var viewer = Reach(from);

        Assert.Equal(TransitionResult.Rejected, viewer.Apply(@event));
        Assert.Equal(from, viewer.State);
    }

    [Theory]
    [InlineData(ViewerState.Connecting)]
    [InlineData(ViewerState.Authenticating)]
    [InlineData(ViewerState.ViewOnly)]
    [InlineData(ViewerState.ControlPending)]
    [InlineData(ViewerState.Controlling)]
    [InlineData(ViewerState.Disconnecting)]
    public void A_lost_connection_always_ends_control(ViewerState from)
    {
        var viewer = Reach(from);

        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.ConnectionLost));
        Assert.Equal(ViewerState.Disconnected, viewer.State);
    }

    [Theory]
    [InlineData(ViewerState.ControlPending)]
    [InlineData(ViewerState.Controlling)]
    public void A_failure_ends_control(ViewerState from)
    {
        var viewer = Reach(from);

        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.Failed));
        Assert.Equal(ViewerState.Failed, viewer.State);
    }

    [Fact]
    public void Control_lifecycle_round_trip()
    {
        var viewer = Reach(ViewerState.ViewOnly);

        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.RequestControl));
        Assert.Equal(ViewerState.ControlPending, viewer.State);
        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.ControlGranted));
        Assert.Equal(ViewerState.Controlling, viewer.State);
        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.ControlRevoked));
        Assert.Equal(ViewerState.ViewOnly, viewer.State);
    }

    [Fact]
    public void Cancelling_a_pending_request_returns_to_view_only()
    {
        var viewer = Reach(ViewerState.ControlPending);

        Assert.Equal(TransitionResult.Allowed, viewer.Apply(ViewerEvent.ReleaseControl));
        Assert.Equal(ViewerState.ViewOnly, viewer.State);
    }

    private static ViewerSession Reach(ViewerState state)
    {
        var viewer = new ViewerSession();
        if (state == ViewerState.Disconnected)
        {
            return viewer;
        }

        viewer.Apply(ViewerEvent.Connect);
        if (state == ViewerState.Connecting)
        {
            return viewer;
        }

        viewer.Apply(ViewerEvent.Connected);
        if (state == ViewerState.Authenticating)
        {
            return viewer;
        }

        viewer.Apply(ViewerEvent.Authenticated);
        if (state == ViewerState.ViewOnly)
        {
            return viewer;
        }

        viewer.Apply(ViewerEvent.RequestControl);
        if (state == ViewerState.ControlPending)
        {
            return viewer;
        }

        viewer.Apply(ViewerEvent.ControlGranted);
        if (state == ViewerState.Controlling)
        {
            return viewer;
        }

        if (state == ViewerState.Disconnecting)
        {
            viewer.Apply(ViewerEvent.Disconnect);
            return viewer;
        }

        if (state == ViewerState.Failed)
        {
            viewer.Apply(ViewerEvent.Failed);
            return viewer;
        }

        throw new ArgumentOutOfRangeException(nameof(state));
    }
}
