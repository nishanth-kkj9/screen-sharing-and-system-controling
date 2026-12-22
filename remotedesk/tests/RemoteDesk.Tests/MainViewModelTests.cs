using RemoteDesk.App.ViewModels;
using RemoteDesk.Core;

namespace RemoteDesk.Tests;

public class MainViewModelTests
{
    [Fact]
    public void Starts_on_the_home_screen()
    {
        var shell = new MainViewModel();

        Assert.Equal(AppScreen.Home, ScreenOf(shell.Current));
    }

    [Fact]
    public void Home_navigation_opens_share_and_connect()
    {
        var shell = new MainViewModel();

        shell.Home.ShareThisComputerCommand.Execute(null);
        Assert.Equal(AppScreen.Share, ScreenOf(shell.Current));

        shell.ShowHomeCommand.Execute(null);
        shell.Home.ConnectToHostCommand.Execute(null);
        Assert.Equal(AppScreen.Connect, ScreenOf(shell.Current));

        shell.ShowShareCommand.Execute(null);
        Assert.Equal(AppScreen.Share, ScreenOf(shell.Current));
        shell.ShowConnectCommand.Execute(null);
        Assert.Equal(AppScreen.Connect, ScreenOf(shell.Current));
    }

    [Fact]
    public void Share_screen_action_is_disabled_and_says_not_available_yet()
    {
        var share = new MainViewModel().Share;

        Assert.Equal("Not available yet", share.ActionLabel);
        Assert.False(share.CanStart);
        Assert.Equal(HostState.Stopped, share.State);
        Assert.Contains("2 Viewers", share.LimitText);
    }

    [Fact]
    public void Connect_screen_action_is_disabled_and_says_not_available_yet()
    {
        var connect = new MainViewModel().Connect;

        Assert.Equal("Not available yet", connect.ActionLabel);
        Assert.False(connect.CanConnect);
        Assert.Equal(ViewerState.Disconnected, connect.State);
    }

    private static AppScreen ScreenOf(ViewModelBase current) => current switch
    {
        HomeViewModel => AppScreen.Home,
        ShareViewModel => AppScreen.Share,
        ConnectViewModel => AppScreen.Connect,
        _ => throw new InvalidOperationException("unknown screen"),
    };
}
