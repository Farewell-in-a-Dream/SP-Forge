// End-to-end probe in a transient UE world, including a preview with no animation tick.
if(Config.HasColors()){
    auto Advance=[&](){UI->Tick(FGeometry(),1.f/60.f);};
    auto Value=[&](const FSPControl& Color){
        auto* Field=FindFProperty<FIntProperty>(PanelClass,Color.Hidden);
        return Field?Field->GetPropertyValue_InContainer(UI):-1;
    };
    auto MatchOne=[&](const FSPControl& Color,int Id){
        if(Value(Color)!=Id)return false;
        auto* Badge=Cast<UTextBlock>(UI->GetWidgetFromName(Color.Status));
        if(!Badge||Badge->GetText().ToString()!=Color.Badge(Id))return false;
        for(auto* Peer:{PaletteTarget,PaletteStill})for(auto Slot:Color.Slots){
            auto* M=Cast<UMaterialInstanceDynamic>(Peer->GetMaterial(Slot));if(!M)return false;
            for(const auto& Parameter:Color.Parameters){
                auto* Img=M->K2_GetTextureParameterValue(*Parameter);
                const FString& Expected=Id==0 && Color.BackParameters.Contains(Parameter)?Color.BackImage:Color.Images[Id];
                if(!Img||Img->GetOutermost()->GetName()!=Expected)return false;
            }
            for(auto Pair:Config.Routes[PaletteRoute].Mirrors)if(Pair.Value==Slot && Peer->GetMaterial(Pair.Key)!=M)return false;
        }
        return true;
    };
    auto LocalColor=[&](const FSPControl& C){
        return C.Palette() && C.Members.ContainsByPredicate([&](int32 I){return Config.Bindings[I].Route==PaletteRoute;});
    };
    auto Matches=[&](const FSPControl& C,int Id){
        for(int32 I:C.Members){
            const auto& B=Config.Bindings[I];
            if(B.Route==PaletteRoute && !MatchOne(B,Id))return false;
        }
        return true;
    };
    int32 TestedPaletteCount=0;
    for(const auto& C:Config.Controls)if(LocalColor(C)){
        ++TestedPaletteCount;
        SP_REQUIRE(Config.Controls.FilterByPredicate([&](const auto& D){return D.Key==C.Key;}).Num()==1,"one input and button per palette chord");
        auto* Card=Cast<UButton>(UI->GetWidgetFromName(C.Button));
        SP_REQUIRE(Card && Card->OnClicked.IsBound(),"palette button bound");
        if(Cold){SP_REQUIRE(Matches(C,1),"cold palette restored before any key");}
        const int Start=Value(C);SP_REQUIRE(Start>=0 && Start<C.Images.Num(),"palette index in range");
        TArray<int> Prior;for(const auto& Other:Config.Controls)if(LocalColor(Other) && Other.Hidden!=C.Hidden)Prior.Add(Value(Other));
        const bool Chord=C.Key.Contains(TEXT("+"));
        if(Chord && !Config.Controls.ContainsByPredicate([&](const auto& O){return !O.Key.Contains(TEXT("+")) && SPPhysical(O.Key)==SPPhysical(C.Key);}) && SPPhysical(Config.PanelKey)!=SPPhysical(C.Key)){
            SimInput->SetTestKey(FKey(*SPPhysical(C.Key)),true);Advance();
            SimInput->SetTestKey(FKey(*SPPhysical(C.Key)),false);Advance();
            SP_REQUIRE(Value(C)==Start,"number without modifier ignored");
        }
        KeyInput(C.Key,true);Advance();Advance();
        const int Next=(Start+1)%C.Images.Num();SP_REQUIRE(Matches(C,Next),"hotkey edge and real MID parameters on two components");
        if(Chord){SetMods(TEXT(""),false);Advance();SP_REQUIRE(Value(C)==Next,"modifier release preserves selection");}
        KeyInput(C.Key,false);Advance();
        for(int32 K=1;K<C.Images.Num();++K){
            Card->OnClicked.Broadcast();Advance();
            SP_REQUIRE(Matches(C,(Next+K)%C.Images.Num()),"button cycles all textures and returns to original");
        }
        if(C.SplitBase()){
            SP_REQUIRE(Matches(C,Start),"synchronized front and back cycle with separate originals");
        }
        int P=0;for(const auto& Other:Config.Controls)if(LocalColor(Other) && Other.Hidden!=C.Hidden){
            SP_REQUIRE(Value(Other)==Prior[P] && (!Prior[P] || Matches(Other,Prior[P])),"other material instance unchanged");++P;
        }
        for(int K=0;K<C.Images.Num() && Value(C)!=1;++K){Card->OnClicked.Broadcast();Advance();}
        auto* Data=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
        auto* Field=Data?FindFProperty<FIntProperty>(Data->GetClass(),C.SaveField):nullptr;
        SP_REQUIRE(Field && Field->GetPropertyValue_InContainer(Data)==1 && Matches(C,1),"palette choice persisted by group");
    }
    if(PaletteRoute!=Config.Local){
        SP_REQUIRE(TestedPaletteCount>0,"passive palette was exercised by active controller");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY PASSIVE COLORS DONE"));
    }else if(TestedPaletteCount)UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLORS DONE"));
}
